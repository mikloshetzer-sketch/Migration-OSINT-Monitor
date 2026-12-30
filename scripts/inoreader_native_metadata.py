"""Optional reported Facebook metadata associated with existing Inoreader posts.

Values are provider-reported candidates, not independently verified Facebook
API data. Missing or conflicting values never become zero or block analysis.
No extra requests, profile identifiers, raw payloads or unobserved target IDs.
"""
import re
from urllib.parse import urlsplit
from scripts.inoreader_metadata_audit import FIELDS, lookup

TABLE = "inoreader_facebook_metadata_v1"
ITEMS = "inoreader_editorial_items_v1"
METRICS = ("share_count","reaction_count")


def init(db):
    db.execute(f"""CREATE TABLE IF NOT EXISTS {TABLE} (
        source_post_id TEXT PRIMARY KEY NOT NULL,
        reported_share_count INTEGER, share_count_field TEXT, share_count_observed_at TEXT,
        reported_reaction_count INTEGER, reaction_count_field TEXT, reaction_count_observed_at TEXT,
        reported_original_post_id TEXT, original_post_field TEXT, original_post_observed_at TEXT
    )""")


def numeric(value):
    return type(value) is int and 0 <= value <= 2**63-1


def counter(item, group):
    hits=[]
    for path,g in FIELDS.items():
        if g != group or any(k.lower().startswith("like") for k in path.split(".")):
            continue
        value=lookup(item,path)
        if numeric(value):
            hits.append((value,path))
    if not hits or len({v for v,_ in hits})!=1:
        return None
    return hits[0]


def public_post_url(value):
    """Recognize only explicit Facebook post permalinks that can join the corpus.
    Group links and redirects are not resolved; no network request is performed.
    """
    if not isinstance(value,str) or len(value)>2048:
        return None
    try:
        u=urlsplit(value)
        if u.scheme!="https" or u.hostname not in {"facebook.com","www.facebook.com","m.facebook.com"} or u.username or u.password or u.port is not None or u.query or u.fragment:
            return None
    except ValueError:
        return None
    m=re.fullmatch(r"/([A-Za-z0-9._-]{1,100})/posts/([A-Za-z0-9._-]{1,150})/?",u.path)
    if not m or m.group(1).lower() in {"groups","share","profile","login","watch","reel"}:
        return None
    return "https://www.facebook.com/"+m.group(1)+"/posts/"+m.group(2)


def target_candidate(item):
    hits=[]
    for path,group in FIELDS.items():
        if group!="repost_reference":
            continue
        raw=lookup(item,path)
        if isinstance(raw,dict):
            urls=[raw.get(k) for k in ("url","permalink_url","permalink")]
        elif isinstance(raw,str):
            urls=[raw]
        else:
            continue
        for url in urls:
            canonical=public_post_url(url)
            if canonical:
                hits.append((canonical,path))
    if not hits or len({v for v,_ in hits})!=1:
        return None
    return hits[0]


def save_counters(db, source_id, item, at):
    for group in METRICS:
        found=counter(item,group)
        if found is None:
            continue
        value,path=found
        db.execute(f"INSERT OR IGNORE INTO {TABLE}(source_post_id) VALUES(?)",(source_id,))
        db.execute(f"""UPDATE {TABLE} SET reported_{group}=?,{group}_field=?,{group}_observed_at=?
          WHERE source_post_id=? AND ({group}_observed_at IS NULL OR {group}_observed_at<=?)""",
          (value,path,at,source_id,at))


def resolve_links(db, candidates, at):
    if not candidates:
        return
    # Match only to an existing Inoreader editorial post. Do not retain any
    # outside-corpus URL or reference, or infer a link from similar content.
    index={}
    for source_id,url in db.execute(f"""SELECT p.source_post_id,p.url FROM collected_posts p
        JOIN {ITEMS} i ON i.source_post_id=p.source_post_id WHERE p.source='FACEBOOK'"""):
        key=public_post_url(url)
        if key:
            index.setdefault(key,set()).add(source_id)
    for source_id,(url,path) in candidates:
        targets=index.get(url,set())
        if len(targets)!=1 or source_id in targets:
            continue
        target=next(iter(targets))
        db.execute(f"INSERT OR IGNORE INTO {TABLE}(source_post_id) VALUES(?)",(source_id,))
        db.execute(f"""UPDATE {TABLE} SET reported_original_post_id=?,original_post_field=?,original_post_observed_at=?
            WHERE source_post_id=? AND (original_post_observed_at IS NULL OR original_post_observed_at<=?)""",
            (target,path,at,source_id,at))


def available(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(TABLE,)).fetchone() is not None


def context(db, source_id):
    """Private, backward-compatible per-post metadata accessor for the shared analyzer.
    No extra metadata is required for analysis; native claims remain unverified.
    """
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(ITEMS,)).fetchone() is None:
        return None
    row=db.execute(f"""SELECT p.source_post_id,i.feed_key,p.url,p.published_at,p.first_collected_at,
        i.provider_ingested_at,i.content_kind,i.original_length FROM collected_posts p
        JOIN {ITEMS} i ON i.source_post_id=p.source_post_id
        WHERE p.source='FACEBOOK' AND p.source_post_id=?""",(source_id,)).fetchone()
    if row is None:
        return None
    keys=("source_post_id","feed_key","url","published_at","first_collected_at",
          "provider_ingested_at","content_kind","original_length")
    result=dict(zip(keys,row))
    optional_keys=("reported_share_count","share_count_field","share_count_observed_at",
                   "reported_reaction_count","reaction_count_field","reaction_count_observed_at",
                   "reported_original_post_id","original_post_field","original_post_observed_at")
    extra=db.execute(f"SELECT {','.join(optional_keys)} FROM {TABLE} WHERE source_post_id=?",(source_id,)).fetchone() if available(db) else None
    result.update(dict(zip(optional_keys,extra)) if extra else dict.fromkeys(optional_keys))
    result["native_fields_verified"]=False
    return result


def summary(db):
    tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if ITEMS not in tables:
        return None
    row=db.execute(f"""SELECT count(*),sum(length(p.source_post_id)>0),sum(length(i.feed_key)>0),
        sum(length(p.url)>0),sum(julianday(p.published_at) IS NOT NULL),
        sum(julianday(p.first_collected_at) IS NOT NULL),sum(julianday(i.provider_ingested_at) IS NOT NULL),
        sum(length(i.content_kind)>0),sum(i.original_length>0)
        FROM collected_posts p JOIN {ITEMS} i ON i.source_post_id=p.source_post_id WHERE p.source='FACEBOOK'""").fetchone()
    fields=("source_post_id","feed_key","url","published_at","first_collected_at","provider_ingested_at","content_kind","original_length")
    out={"method":"inoreader_optional_facebook_metadata_v2","stored_editorial_records":row[0],
         "base_field_coverage":dict(zip(fields,(v or 0 for v in row[1:]))),
         "optional_field_coverage":dict.fromkeys(("reported_share_count","reported_reaction_count","reported_original_post_id"),0),
         "native_fields_verified":False,"optional_capture_enabled":TABLE in tables}
    if TABLE in tables:
        row=db.execute(f"""SELECT sum(m.reported_share_count IS NOT NULL),sum(m.reported_reaction_count IS NOT NULL),
          sum(m.reported_original_post_id IS NOT NULL AND EXISTS (SELECT 1 FROM collected_posts q
             JOIN {ITEMS} j ON j.source_post_id=q.source_post_id WHERE q.source='FACEBOOK'
             AND q.source_post_id=m.reported_original_post_id))
          FROM {TABLE} m JOIN collected_posts p ON p.source_post_id=m.source_post_id
          JOIN {ITEMS} i ON i.source_post_id=m.source_post_id WHERE p.source='FACEBOOK'""").fetchone()
        out["optional_field_coverage"]=dict(zip(out["optional_field_coverage"],(v or 0 for v in row)))
    return out
