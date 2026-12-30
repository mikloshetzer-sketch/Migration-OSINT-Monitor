"""Native sharing metadata already supplied by X and Telegram.

Keep the existing per-run aggregate. For X and Telegram, retain native
content references and public counters in the existing source database.
No additional API requests, author identifiers, URLs or text in these tables.
"""
import re
from database.telegram_native_metadata import create_schema as create_telegram_schema, store as store_telegram_native_post, summary as summarize_telegram_native_posts
SCHEMA_SQL = '''CREATE TABLE IF NOT EXISTS native_share_run_v1 (
    run_id INTEGER NOT NULL,
    platform TEXT NOT NULL CHECK(platform IN ('X','TELEGRAM')),
    observations INTEGER NOT NULL DEFAULT 0,
    native_original INTEGER NOT NULL DEFAULT 0,
    native_repost INTEGER NOT NULL DEFAULT 0,
    native_quote INTEGER NOT NULL DEFAULT 0,
    native_reply INTEGER NOT NULL DEFAULT 0,
    native_type_unknown INTEGER NOT NULL DEFAULT 0,
    forwards_known INTEGER NOT NULL DEFAULT 0,
    forwards_positive INTEGER NOT NULL DEFAULT 0,
    forwards_sum INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (run_id,platform)
)'''
UPSERT_SQL = '''INSERT INTO native_share_run_v1
(run_id,platform,observations,native_original,native_repost,native_quote,native_reply,native_type_unknown,forwards_known,forwards_positive,forwards_sum)
VALUES (?,?,1,?,?,?,?,?,?,?,?)
ON CONFLICT(run_id,platform) DO UPDATE SET
 observations=observations+1,
 native_original=native_original+excluded.native_original,
 native_repost=native_repost+excluded.native_repost,
 native_quote=native_quote+excluded.native_quote,
 native_reply=native_reply+excluded.native_reply,
 native_type_unknown=native_type_unknown+excluded.native_type_unknown,
 forwards_known=forwards_known+excluded.forwards_known,
 forwards_positive=forwards_positive+excluded.forwards_positive,
 forwards_sum=forwards_sum+excluded.forwards_sum'''


X_POST_TABLE = "native_x_post_v1"
X_LINK_TABLE = "native_x_reference_v1"
X_METRICS = ("retweet_count","quote_count","reply_count","like_count","bookmark_count","impression_count")
X_RELATIONS = ("retweeted","quoted","replied_to")

X_POST_DDL = """CREATE TABLE IF NOT EXISTS native_x_post_v1 (
    source_post_id TEXT PRIMARY KEY NOT NULL,
    first_observed_run INTEGER NOT NULL,
    last_observed_run INTEGER NOT NULL,
    metrics_observed_run INTEGER,
    retweet_count INTEGER, quote_count INTEGER, reply_count INTEGER, like_count INTEGER,
    bookmark_count INTEGER, impression_count INTEGER
)"""
X_LINK_DDL = """CREATE TABLE IF NOT EXISTS native_x_reference_v1 (
    source_post_id TEXT NOT NULL,
    relation_type TEXT NOT NULL CHECK(relation_type IN ('retweeted','quoted','replied_to')),
    referenced_post_id TEXT NOT NULL,
    first_observed_run INTEGER NOT NULL,
    last_observed_run INTEGER NOT NULL,
    PRIMARY KEY (source_post_id,relation_type,referenced_post_id),
    CHECK(source_post_id<>referenced_post_id)
)"""

def create_native_share_schema(execute):
    execute(SCHEMA_SQL)
    execute(X_POST_DDL)
    execute(X_LINK_DDL)
    create_telegram_schema(execute)
    execute("CREATE INDEX IF NOT EXISTS idx_native_x_reference_target_v1 ON native_x_reference_v1(referenced_post_id,relation_type)")

def native_post_id(value):
    # X collector emits native ID as string; never accept URL, fallback ID or author ID.
    if type(value) is int and value>0: value=str(value)
    return value if isinstance(value,str) and re.fullmatch(r"[1-9][0-9]{0,19}",value) else None

def metric(value):
    return value if type(value) is int and 0<=value<=2**63-1 else None

def store_x_native_post(execute, post, run_id):
    ident=native_post_id(post.get("post_id"))
    if ident is None: return
    m=post.get("public_metrics")
    values=tuple(metric(m.get(k)) for k in X_METRICS) if isinstance(m,dict) else (None,)*len(X_METRICS)
    mr=run_id if any(v is not None for v in values) else None
    # Keep one latest actual metric snapshot. Unknown counters are NULL, never zero.
    cols=",".join(X_METRICS)
    update=",".join(f"{k}=CASE WHEN excluded.metrics_observed_run IS NOT NULL AND (metrics_observed_run IS NULL OR excluded.metrics_observed_run>=metrics_observed_run) THEN excluded.{k} ELSE {k} END" for k in X_METRICS)
    execute(f"""INSERT INTO {X_POST_TABLE}(source_post_id,first_observed_run,last_observed_run,metrics_observed_run,{cols})
        VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(source_post_id) DO UPDATE SET
        first_observed_run=min(first_observed_run,excluded.first_observed_run),
        last_observed_run=max(last_observed_run,excluded.last_observed_run),
        {update},
        metrics_observed_run=CASE WHEN excluded.metrics_observed_run IS NOT NULL AND (metrics_observed_run IS NULL OR excluded.metrics_observed_run>=metrics_observed_run) THEN excluded.metrics_observed_run ELSE metrics_observed_run END""",
        (ident,run_id,run_id,mr,*values))
    refs=post.get("referenced_tweets")
    if not isinstance(refs,list): return
    good=set()
    for ref in refs:
        if not isinstance(ref,dict):continue
        kind=ref.get("type")
        target=native_post_id(ref.get("id"))
        if kind in X_RELATIONS and target is not None and ident!=target:
            good.add((kind,target))
    for kind,target in sorted(good):
        execute(f"""INSERT INTO {X_LINK_TABLE} VALUES(?,?,?,?,?)
            ON CONFLICT(source_post_id,relation_type,referenced_post_id) DO UPDATE SET
            first_observed_run=min(first_observed_run,excluded.first_observed_run),
            last_observed_run=max(last_observed_run,excluded.last_observed_run)""",
            (ident,kind,target,run_id,run_id))

def summarize_x_native_posts(db):
    """Read-only aggregate. Never return native IDs, texts, paths or per-post counters."""
    tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not {X_POST_TABLE,X_LINK_TABLE}<=tables:return None
    total=db.execute("SELECT count(*) FROM collected_posts WHERE source='X'").fetchone()[0]
    p=db.execute(f"""SELECT count(*),sum(m.metrics_observed_run IS NOT NULL),min(m.first_observed_run),max(m.last_observed_run)
        FROM {X_POST_TABLE} m WHERE EXISTS(SELECT 1 FROM collected_posts p WHERE p.source='X' AND p.source_post_id=m.source_post_id)""").fetchone()
    result={"method":"native_x_content_reference_v1","stored_x_records":total,"native_metadata_records":p[0],
            "public_metric_records":p[1] or 0,"first_monitor_run":p[2],"last_monitor_run":p[3],
            "relationships":{},"historical_backfill":False,"independent_verification":False}
    for kind in X_RELATIONS:
        r=db.execute(f"""SELECT count(*),count(DISTINCT r.source_post_id),
            coalesce(sum(EXISTS(SELECT 1 FROM collected_posts p WHERE p.source='X' AND p.source_post_id=r.referenced_post_id)),0)
            FROM {X_LINK_TABLE} r WHERE r.relation_type=? AND EXISTS(
              SELECT 1 FROM collected_posts p WHERE p.source='X' AND p.source_post_id=r.source_post_id)""",(kind,)).fetchone()
        result["relationships"][kind]={"links":r[0],"observed_posts":r[1],"target_in_corpus_links":r[2]}
    result["posts_with_native_reference"]=db.execute(f"""SELECT count(DISTINCT r.source_post_id) FROM {X_LINK_TABLE} r
        WHERE EXISTS(SELECT 1 FROM collected_posts p WHERE p.source='X' AND p.source_post_id=r.source_post_id)""").fetchone()[0]
    return result


def native_share_values(post, source):
    """Use explicit native signals only; missing fields remain unknown."""
    if source == 'X':
        kind=post.get('post_type')
        refs=post.get('referenced_tweets')
        types={r.get('type') for r in refs if isinstance(r,dict) and isinstance(r.get('type'),str)} if isinstance(refs,list) else set()
        if 'retweeted' in types and post.get('is_repost') is True: kind='REPOST'
        elif 'quoted' in types and post.get('is_quote') is True: kind='QUOTE'
        elif 'replied_to' in types and post.get('is_reply') is True: kind='REPLY'
        elif kind=='ORIGINAL' and isinstance(refs,list) and not refs and all(post.get(k) is False for k in ('is_repost','is_quote','is_reply')):kind='ORIGINAL'
        else:kind='UNKNOWN'
        return tuple(int(kind==k) for k in ('ORIGINAL','REPOST','QUOTE','REPLY','UNKNOWN'))+(0,0,0)
    if source=='TELEGRAM':
        metrics=post.get('public_metrics')
        value=metrics.get('forwards') if isinstance(metrics,dict) else None
        known=type(value) is int and 0<=value<=2**31-1
        return (0,0,0,0,0,int(known),int(known and value>0),value if known else 0)
    return None


def store_native_share_observation(execute, post, source, run_id):
    """Call once per collected record per run, in existing transaction."""
    values=native_share_values(post,source)
    if values is not None:
        if type(run_id) is not int or run_id<=0:raise ValueError('invalid monitor run')
        execute(UPSERT_SQL,(run_id,source,*values))
        if source=="X":store_x_native_post(execute,post,run_id)
        if source=="TELEGRAM":store_telegram_native_post(execute,post,run_id)


