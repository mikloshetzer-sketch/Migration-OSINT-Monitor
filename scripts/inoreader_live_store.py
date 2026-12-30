"""Private corpus integration for the user-reviewed Inoreader editorial folder."""
import hashlib
import json
import re
import sqlite3
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from inoreader_readonly_sample import body_text
from scripts import inoreader_native_metadata as native

ITEMS = "inoreader_editorial_items_v1"
RUNS = "inoreader_editorial_runs_v1"
CURSORS = "inoreader_editorial_cursors_v1"
GROUP = "inoreader_editorial"
MAX_TEXT = 12000

def key(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()

def time_value(value, scale, now):
    try:
        if isinstance(value, bool): return None
        dt = datetime.fromtimestamp(float(value)/scale, timezone.utc)
        return dt if datetime(2000,1,1,tzinfo=timezone.utc) <= dt <= now + timedelta(minutes=5) else None
    except (ValueError, TypeError, OverflowError, OSError):
        return None

def sql_time(dt):
    return dt.astimezone(timezone.utc).replace(tzinfo=None).isoformat(" ", timespec="microseconds")

def canonical(item):
    links = item.get("canonical")
    if not isinstance(links,list): return None
    for link in links:
        if not isinstance(link,dict) or not isinstance(link.get("href"),str): continue
        try:
            u=urlsplit(link["href"])
            if u.scheme not in ("http","https") or not u.hostname or u.username or u.password or len(link["href"])>2048: continue
            # Keep original path only when removing the query does not erase the item reference.
            if u.query or not u.path.strip("/") or u.path.endswith((".php", "/profile")): continue
            return urlunsplit((u.scheme,u.netloc,u.path,"",""))
        except ValueError: continue
    return None

def classify(text):
    from analysis.noise_filter import NoiseFilter
    from analysis.operational_event_filter import OperationalEventFilter
    if NoiseFilter().is_noise(text): return "noise"
    if OperationalEventFilter().is_operational(text): return "operational"
    # No contact details in this editorial corpus. This is a conservative filter,
    # not a guarantee of anonymization or a substitute for reviewed source scope.
    if re.search(r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b|(?<!\w)\+\d[\d ()-]{7,}\d",text):
        return "contact"
    return None

def open_db(path):
    db=sqlite3.connect(Path(path).resolve().as_uri()+"?mode=rw",uri=True,timeout=30)
    db.row_factory=sqlite3.Row
    cols={r[1] for r in db.execute("PRAGMA table_info(collected_posts)")}
    required=set("id source source_post_id text author language published_at url first_collected_at last_collected_at collection_count first_query_group last_query_group is_noise is_operational operational_confidence influence_detected".split())
    if not required<=cols:
        db.close(); raise ValueError("INOREADER_SOURCE_SCHEMA_MISMATCH")
    return db

def init(db):
    native.init(db)
    db.execute(f"""CREATE TABLE IF NOT EXISTS {ITEMS} (
        source_post_id TEXT PRIMARY KEY, feed_key TEXT NOT NULL, provider_ingested_at TEXT,
        content_kind TEXT NOT NULL, original_length INTEGER NOT NULL,
        last_workflow_run TEXT NOT NULL, native_share_type TEXT NOT NULL DEFAULT 'unknown')""")
    db.execute(f"""CREATE TABLE IF NOT EXISTS {RUNS} (
        run_id TEXT PRIMARY KEY, completed_at TEXT NOT NULL, report_json TEXT NOT NULL)""")
    db.execute(f"""CREATE TABLE IF NOT EXISTS {CURSORS} (
        feed_key TEXT PRIMARY KEY, window_start INTEGER NOT NULL, continuation TEXT)""")

def cursor(db, feed, now):
    row=db.execute(f"SELECT window_start,continuation FROM {CURSORS} WHERE feed_key=?",(key(feed),)).fetchone()
    return (row[0],row[1]) if row else (int((now-timedelta(days=7)).timestamp()),None)

def save_cursor(db, feed, since, continuation, now):
    # Complete window -> two-day overlap. A partial window is resumed exactly.
    start=since if continuation else int((now-timedelta(days=2)).timestamp())
    db.execute(f"INSERT INTO {CURSORS} VALUES(?,?,?) ON CONFLICT(feed_key) DO UPDATE SET window_start=excluded.window_start,continuation=excluded.continuation",(key(feed),start,continuation))

def store_item(db, item, feed, run_id, now, gate=classify, pending_links=None):
    if not isinstance(item,dict): return "invalid"
    ident=item.get("id")
    published=time_value(item.get("published"),1,now)
    if not isinstance(ident,str) or not ident.strip() or len(ident)>2048 or not published: return "invalid"
    if published>now: return "invalid"
    body=body_text(item)
    title=item.get("title")
    title=" ".join(title.split()) if isinstance(title,str) else ""
    text=body if not title or title.casefold() in body.casefold() else (title+"\n"+body).strip()
    if len(text)<45: return "short"
    reason=gate(text)
    if reason: return reason
    post_id="inoreader:"+key(ident)
    ingested=(time_value(item.get("timestampUsec"),1000000,now) or time_value(item.get("crawlTimeMsec"),1000,now))
    link=canonical(item)
    previous=db.execute(f"SELECT last_workflow_run FROM {ITEMS} WHERE source_post_id=?",(post_id,)).fetchone()
    row=db.execute("SELECT id,text,published_at,url FROM collected_posts WHERE source='FACEBOOK' AND source_post_id=?",(post_id,)).fetchone()
    dt=sql_time(published); observed=sql_time(now); clipped=text[:MAX_TEXT]
    if row:
        changed=(row["text"],row["published_at"],row["url"])!=(clipped,dt,link)
        if previous and previous[0]==run_id: return "duplicate_in_run"
        db.execute("""UPDATE collected_posts SET text=?,published_at=?,url=?,last_collected_at=?,
            collection_count=collection_count+1 WHERE id=?""",(clipped,dt,link,observed,row["id"]))
        result="updated" if changed else "existing"
    else:
        db.execute("""INSERT INTO collected_posts(source,source_post_id,author,text,language,published_at,url,
            first_collected_at,last_collected_at,collection_count,first_query_group,last_query_group,
            is_noise,is_operational,operational_confidence,influence_detected)
            VALUES('FACEBOOK',?,NULL,?,NULL,?,?,?, ?,1,?,?,0,0,NULL,0)""",
            (post_id,clipped,dt,link,observed,observed,GROUP,GROUP))
        result="inserted"
    db.execute(f"""INSERT INTO {ITEMS}(source_post_id,feed_key,provider_ingested_at,content_kind,original_length,last_workflow_run)
        VALUES(?,?,?,?,?,?) ON CONFLICT(source_post_id) DO UPDATE SET
        provider_ingested_at=COALESCE(excluded.provider_ingested_at,provider_ingested_at),
        content_kind=excluded.content_kind,original_length=excluded.original_length,last_workflow_run=excluded.last_workflow_run""",
        (post_id,key(feed),ingested.isoformat() if ingested else None,"summary" if body else "title",len(text),run_id))
    native.save_counters(db,post_id,item,now.isoformat())
    candidate=native.target_candidate(item)
    if candidate:
        if pending_links is None:
            native.resolve_links(db,[(post_id,candidate)],now.isoformat())
        else:
            pending_links.append((post_id,candidate))
    return result

def finish(db, run_id, now, stats):
    db.execute(f"INSERT OR REPLACE INTO {RUNS} VALUES(?,?,?)",(run_id,now.isoformat(),json.dumps(stats,sort_keys=True)))

