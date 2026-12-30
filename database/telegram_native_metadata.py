"""Public broadcast message metadata from the existing Telegram collector.
No new Telegram requests. Store counters and only corpus-resolved content links.
"""
import re

POST_TABLE = "native_telegram_post_v1"
LINK_TABLE = "native_telegram_reference_v1"
METRICS = ("views", "forwards")
RELATIONS = ("forward", "reply")


def key(channel_id, message_id):
    parts = []
    for value in (channel_id, message_id):
        if type(value) is int:
            value = str(value)
        if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{0,18}", value):
            return None
        parts.append(value)
    return ":".join(parts)


def valid_key(value):
    if not isinstance(value, str) or value.count(":") != 1:
        return None
    return key(*value.split(":"))


def extract(message, channel_id, peer_channel_type):
    """Only channel-content references. Never inspect or return user names/IDs."""
    result = {"observed": True, "forward_header": None, "references": []}
    if hasattr(message, "fwd_from"):
        fwd = message.fwd_from
        result["forward_header"] = fwd is not None and not bool(getattr(fwd, "imported", False))
        if result["forward_header"]:
            peer = getattr(fwd, "from_id", None)
            if isinstance(peer, peer_channel_type):
                target = key(getattr(peer, "channel_id", None), getattr(fwd,"channel_post",None))
                if target:
                    result["references"].append({"type":"forward", "target":target})
    reply = getattr(message, "reply_to", None)
    if reply is not None and not any(bool(getattr(reply, k, False)) for k in
            ("reply_to_scheduled", "reply_to_ephemeral", "forum_topic")) and getattr(reply,"reply_from",None) is None:
        peer = getattr(reply, "reply_to_peer_id", None)
        # A cross-chat reply may name a discussion group rather than a broadcast.
        # Only unambiguous same-channel references are handled.
        if peer is None or (isinstance(peer, peer_channel_type)
                            and str(getattr(peer,"channel_id","")) == str(channel_id)):
            target = key(channel_id, getattr(reply,"reply_to_msg_id",None))
            if target:
                result["references"].append({"type":"reply", "target":target})
    return result


def create_schema(execute):
    execute(f"""CREATE TABLE IF NOT EXISTS {POST_TABLE} (
        source_post_id TEXT PRIMARY KEY NOT NULL,
        first_observed_run INTEGER NOT NULL,
        last_observed_run INTEGER NOT NULL,
        metrics_observed_run INTEGER,
        views INTEGER,
        forwards INTEGER,
        forward_header_observed INTEGER
    )""")
    execute(f"""CREATE TABLE IF NOT EXISTS {LINK_TABLE} (
        source_post_id TEXT NOT NULL,
        relation_type TEXT NOT NULL CHECK(relation_type IN ('forward','reply')),
        referenced_post_id TEXT NOT NULL,
        first_observed_run INTEGER NOT NULL,
        last_observed_run INTEGER NOT NULL,
        PRIMARY KEY(source_post_id,relation_type,referenced_post_id),
        CHECK(source_post_id<>referenced_post_id)
    )""")
    execute(f"CREATE INDEX IF NOT EXISTS idx_native_telegram_target_v1 ON {LINK_TABLE}(referenced_post_id,relation_type)")


def metric(value):
    return value if type(value) is int and 0 <= value <= 2**63-1 else None


def store(execute, post, run_id):
    ident = valid_key(post.get("post_id"))
    meta = post.get("native_telegram_metadata")
    if not ident or not isinstance(meta,dict) or meta.get("observed") is not True:
        return
    if str(post.get("telegram_channel_id")) != ident.split(":")[0]:
        return
    metrics = post.get("public_metrics")
    values = tuple(metric(metrics.get(k)) for k in METRICS) if isinstance(metrics,dict) else (None,None)
    mr = run_id if any(v is not None for v in values) else None
    flag = meta.get("forward_header")
    flag = int(flag) if type(flag) is bool else None
    update = ",".join(f"{k}=CASE WHEN excluded.metrics_observed_run IS NOT NULL AND "
         f"(metrics_observed_run IS NULL OR excluded.metrics_observed_run>=metrics_observed_run) THEN excluded.{k} ELSE {k} END" for k in METRICS)
    execute(f"""INSERT INTO {POST_TABLE} VALUES(?,?,?,?,?,?,?)
        ON CONFLICT(source_post_id) DO UPDATE SET
          first_observed_run=min(first_observed_run,excluded.first_observed_run),
          last_observed_run=max(last_observed_run,excluded.last_observed_run),
          {update},
          metrics_observed_run=CASE WHEN excluded.metrics_observed_run IS NOT NULL AND
          (metrics_observed_run IS NULL OR excluded.metrics_observed_run>=metrics_observed_run)
          THEN excluded.metrics_observed_run ELSE metrics_observed_run END,
          forward_header_observed=CASE
              WHEN forward_header_observed=1 OR excluded.forward_header_observed=1 THEN 1
              WHEN forward_header_observed=0 OR excluded.forward_header_observed=0 THEN 0
              ELSE NULL END""",(ident,run_id,run_id,mr,*values,flag))
    refs = meta.get("references")
    if not isinstance(refs,list):
        return
    for ref in refs:
        if not isinstance(ref,dict):
            continue
        kind,target=ref.get("type"),valid_key(ref.get("target"))
        if kind not in RELATIONS or target is None or target==ident:
            continue
        if kind=="forward" and flag!=1:
            continue
        if kind=="reply" and target.split(":")[0]!=ident.split(":")[0]:
            continue
        # The forwarding header alone does not establish that the referenced
        # channel is public. Do not retain the target unless it is already
        # a stored public-channel post with a public t.me/<username>/<id> URL.
        # The existing collector supplies only public broadcast channel posts.
        row=execute("SELECT url FROM collected_posts WHERE source='TELEGRAM' AND source_post_id=?",
                    (target,)).fetchone()
        url=row[0] if row else None
        if not isinstance(url,str) or not re.fullmatch(
                r"https://t\.me/[A-Za-z][A-Za-z0-9_]{3,31}/" + target.split(":")[1],
                url,flags=re.IGNORECASE):
            continue
        if url.split("/")[3].lower() in {"joinchat","private","share"}:
            continue
        execute(f"""INSERT INTO {LINK_TABLE} VALUES(?,?,?,?,?)
            ON CONFLICT(source_post_id,relation_type,referenced_post_id) DO UPDATE SET
                first_observed_run=min(first_observed_run,excluded.first_observed_run),
                last_observed_run=max(last_observed_run,excluded.last_observed_run)""",
            (ident,kind,target,run_id,run_id))


def summary(db):
    tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not {POST_TABLE,LINK_TABLE}<=tables:
        return None
    total=db.execute("SELECT count(*) FROM collected_posts WHERE source='TELEGRAM'").fetchone()[0]
    row=db.execute(f"""SELECT count(*),sum(metrics_observed_run IS NOT NULL),
      sum(views IS NOT NULL),sum(forwards IS NOT NULL),sum(forwards>0),
      sum(forward_header_observed IS NOT NULL),sum(forward_header_observed=1),
      min(first_observed_run),max(last_observed_run)
      FROM {POST_TABLE} m WHERE EXISTS(SELECT 1 FROM collected_posts p
      WHERE p.source='TELEGRAM' AND p.source_post_id=m.source_post_id)""").fetchone()
    out={"method":"native_telegram_content_metadata_v1","stored_telegram_records":total,
         "native_metadata_records":row[0],"public_metric_records":row[1] or 0,
         "metric_field_coverage":{"views":row[2] or 0,"forwards":row[3] or 0},
         "posts_with_positive_forward_count":row[4] or 0,
         "forward_header_known_records":row[5] or 0,"forward_header_present_records":row[6] or 0,
         "first_monitor_run":row[7],"last_monitor_run":row[8],"relationships":{},
         "historical_backfill":False,"independent_verification":False,
         "scope":"existing public broadcast corpus only; unresolved target IDs not stored"}
    for kind in RELATIONS:
        r=db.execute(f"""SELECT count(*),count(DISTINCT r.source_post_id),
            coalesce(sum(EXISTS(SELECT 1 FROM collected_posts p WHERE p.source='TELEGRAM'
             AND p.source_post_id=r.referenced_post_id)),0)
            FROM {LINK_TABLE} r WHERE relation_type=? AND EXISTS(
              SELECT 1 FROM collected_posts p WHERE p.source='TELEGRAM' AND p.source_post_id=r.source_post_id)""",(kind,)).fetchone()
        out["relationships"][kind]={"links":r[0],"observed_posts":r[1],"target_in_corpus_links":r[2]}
    return out
