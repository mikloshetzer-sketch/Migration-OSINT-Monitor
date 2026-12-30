"""Bounded public status metadata enrichment of already collected Mastodon records."""
import argparse
import json
import re
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request

HOSTS = frozenset(("mastodon.social", "mstdn.social"))
CAP = 40
HOST_CAP = 20
POSTS = "native_mastodon_post_v1"
LINKS = "native_mastodon_reference_v1"
ATTEMPTS = "native_mastodon_attempt_v1"
RUNS = "native_mastodon_run_v1"
METRICS = ("reblogs_count", "replies_count", "favourites_count", "quotes_count")

def identifier(v):
    return v if isinstance(v,str) and re.fullmatch(r"[1-9][0-9]{0,29}",v) else None

def status_key(url):
    if not isinstance(url,str) or len(url)>2048:return None
    try:
        p=urlsplit(url)
        if p.scheme!="https" or p.username or p.password or p.port not in (None,443) or p.query or p.fragment:return None
        if p.hostname not in HOSTS:return None
        m=re.fullmatch(r"/(?:@[A-Za-z0-9_]+/|users/[A-Za-z0-9_]+/statuses/)([1-9][0-9]{0,29})/?",p.path)
        return (p.hostname,m.group(1)) if m else None
    except ValueError:return None

def init(db):
    db.execute(f"""CREATE TABLE IF NOT EXISTS {POSTS} (
        instance TEXT NOT NULL, status_id TEXT NOT NULL, source_post_id TEXT NOT NULL,
        first_observed_at TEXT NOT NULL, last_observed_at TEXT NOT NULL,
        reblogs_count INTEGER, replies_count INTEGER, favourites_count INTEGER, quotes_count INTEGER,
        PRIMARY KEY(instance,status_id))""")
    db.execute(f"""CREATE TABLE IF NOT EXISTS {LINKS} (
        instance TEXT NOT NULL,status_id TEXT NOT NULL,relation_type TEXT NOT NULL CHECK(relation_type IN ('boost','reply')),
        target_local_id TEXT NOT NULL,first_observed_at TEXT NOT NULL,last_observed_at TEXT NOT NULL,
        PRIMARY KEY(instance,status_id,relation_type,target_local_id),CHECK(status_id<>target_local_id))""")
    db.execute(f"""CREATE TABLE IF NOT EXISTS {ATTEMPTS} (
        instance TEXT NOT NULL,status_id TEXT NOT NULL,attempted_at TEXT NOT NULL,status TEXT NOT NULL,
        PRIMARY KEY(instance,status_id))""")
    db.execute(f"""CREATE TABLE IF NOT EXISTS {RUNS} (
        run_id TEXT PRIMARY KEY,finished_at TEXT NOT NULL,report_json TEXT NOT NULL)""")

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*a,**kw): return None

def fetch(host,status_id):
    if host not in HOSTS or identifier(status_id) is None:return "invalid",None
    req=Request(f"https://{host}/api/v1/statuses/{status_id}",headers={"Accept":"application/json","User-Agent":"MigrationOSINTMonitor/metadata-1.0"})
    try:
        with build_opener(NoRedirect()).open(req,timeout=8) as r:
            raw=r.read(1_000_001)
            if len(raw)>1_000_000:return "invalid",None
            return "ok",json.loads(raw)
    except HTTPError as e:
        if e.code==429:return "rate_limited",None
        if e.code in (401,403,404,410):return "unavailable",None
        return "network_error",None
    except (URLError,TimeoutError,OSError,ValueError):
        return "network_error",None

def valid_status(host,sid,data):
    if not isinstance(data,dict) or data.get("visibility")!="public" or identifier(data.get("id"))!=sid:return False
    return any(status_key(data.get(k))==(host,sid) for k in ("url","uri"))

def valid_metric(v):
    return v if type(v) is int and 0<=v<=2**63-1 else None

def store(db, host,sid,source_id,data,now):
    if not valid_status(host,sid,data):return False
    metrics=tuple(valid_metric(data.get(k)) for k in METRICS)
    db.execute(f"""INSERT INTO {POSTS} VALUES(?,?,?,?,?,?,?,?,?)
        ON CONFLICT(instance,status_id) DO UPDATE SET source_post_id=excluded.source_post_id,
        last_observed_at=excluded.last_observed_at,reblogs_count=excluded.reblogs_count,replies_count=excluded.replies_count,
        favourites_count=excluded.favourites_count,quotes_count=excluded.quotes_count""",
        (host,sid,source_id,now,now,*metrics))
    relations=[]
    rb=data.get("reblog")
    if isinstance(rb,dict) and rb.get("visibility")=="public":
        relations.append(("boost",identifier(rb.get("id"))))
    # Reply target ID is local to this instance. Never infer identity from text.
    relations.append(("reply",identifier(data.get("in_reply_to_id"))))
    for kind,target in relations:
        if target and target!=sid:
            db.execute(f"""INSERT INTO {LINKS} VALUES(?,?,?,?,?,?)
                ON CONFLICT(instance,status_id,relation_type,target_local_id) DO UPDATE SET last_observed_at=excluded.last_observed_at""",
                (host,sid,kind,target,now,now))
    return True

def candidates(db,now):
    recent=(now-timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
    cutoff=(now-timedelta(hours=24)).isoformat()
    recent_rows=list(db.execute("""SELECT source_post_id,url FROM collected_posts WHERE source='MASTODON'
      AND is_noise=0 AND is_operational=0 AND julianday(last_collected_at)>=julianday(?) ORDER BY last_collected_at,source_post_id""",(recent,)))
    attempts={(r[0],r[1]):r[2] for r in db.execute(f"SELECT instance,status_id,attempted_at FROM {ATTEMPTS}")}
    observed={(r[0],r[1]) for r in db.execute(f"SELECT instance,status_id FROM {POSTS}")}
    eligible={}; unsupported=0
    for source_id,url in recent_rows:
        key=status_key(url)
        if key is None or source_id!="mastodon_"+key[1]:unsupported+=1;continue
        eligible[key]=source_id
    due=[(key,source_id) for key,source_id in eligible.items() if attempts.get(key,"")<cutoff]
    due.sort(key=lambda i:(i[0] in observed,attempts.get(i[0],"")))
    return due,len(recent_rows),unsupported,len(eligible)

def run(db,run_id,now=None,request=fetch,sleep=time.sleep):
    now=now or datetime.now(timezone.utc)
    stamp=now.isoformat()
    if not re.fullmatch(r"[0-9]{1,30}",str(run_id)):raise ValueError("invalid run ID")
    with db:init(db)
    prior=db.execute(f"SELECT report_json FROM {RUNS} WHERE run_id=?",(str(run_id),)).fetchone()
    if prior:return json.loads(prior[0])
    due,recent,unsupported,eligible=candidates(db,now)
    report={"recent_scope":recent,"unsupported_source_or_id":unsupported,"eligible_source_records":eligible,
            "due_before_run":len(due),"requests":0,"success":0,"unavailable":0,"invalid":0,
            "rate_limited":0,"network_error":0,"deferred":0}
    used={};blocked=set()
    for (host,sid),source_id in due:
        if report["requests"]>=CAP or used.get(host,0)>=HOST_CAP or host in blocked:
            report["deferred"]+=1;continue
        if report["requests"]:sleep(0.25)
        status,data=request(host,sid)
        used[host]=used.get(host,0)+1;report["requests"]+=1
        with db:
            if status=="ok":status="success" if store(db,host,sid,source_id,data,stamp) else "invalid"
            if status not in ("success","unavailable","invalid","rate_limited","network_error"):status="network_error"
            db.execute(f"""INSERT INTO {ATTEMPTS} VALUES(?,?,?,?) ON CONFLICT(instance,status_id)
              DO UPDATE SET attempted_at=excluded.attempted_at,status=excluded.status""",(host,sid,stamp,status))
        report[status]+=1
        if status in ("rate_limited","network_error"):blocked.add(host)
    with db:db.execute(f"INSERT INTO {RUNS} VALUES(?,?,?)",(str(run_id),stamp,json.dumps(report,sort_keys=True)))
    return report

def summary(db):
    tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not {POSTS,LINKS,RUNS}<=tables:return None
    current=list(db.execute("SELECT source_post_id,url FROM collected_posts WHERE source='MASTODON'"))
    corpus={key:source_id for source_id,url in current if (key:=status_key(url)) and source_id=="mastodon_"+key[1]}
    verified={};metric_count=0;metric_coverage=dict.fromkeys(METRICS,0)
    for r in db.execute(f"SELECT instance,status_id,source_post_id,{','.join(METRICS)} FROM {POSTS}"):
        key=(r[0],r[1])
        if corpus.get(key)!=r[2]:continue
        verified[key]=r[2]
        metric_count+=any(x is not None for x in r[3:])
        for field,v in zip(METRICS,r[3:]):metric_coverage[field]+=v is not None
    rel={k:{"links":0,"observed_posts":0,"target_in_corpus_links":0} for k in ("boost","reply")}
    sources={k:set() for k in rel}
    for host,sid,kind,target in db.execute(f"SELECT instance,status_id,relation_type,target_local_id FROM {LINKS}"):
        if (host,sid) not in verified or kind not in rel:continue
        rel[kind]["links"]+=1;sources[kind].add((host,sid))
        rel[kind]["target_in_corpus_links"]+=int((host,target) in verified)
    for kind in rel:rel[kind]["observed_posts"]=len(sources[kind])
    row=db.execute(f"SELECT finished_at,report_json FROM {RUNS} ORDER BY finished_at DESC LIMIT 1").fetchone()
    return {"method":"mastodon_public_status_metadata_v1","stored_mastodon_records":len(current),
            "supported_host_identity_records":len(corpus),"native_metadata_records":len(verified),
            "public_metric_records":metric_count,"metric_field_coverage":metric_coverage,
            "posts_with_native_reference":len(set().union(*sources.values())),"relationships":rel,
            "last_run":{"at":row[0],**json.loads(row[1])} if row else None,
            "historical_backfill":False,"independent_verification":False,
            "scope":"public status endpoints on two existing RSS instances; target matches only verified same-instance IDs"}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--db",type=Path,default=Path("database/migration_osint_monitor.db"))
    p.add_argument("--run-id",required=True)
    a=p.parse_args()
    with closing(sqlite3.connect(a.db.resolve().as_uri()+"?mode=rw",uri=True,timeout=30)) as db:
        report=run(db,a.run_id)
        print("MASTODON_NATIVE_METADATA",json.dumps(report,sort_keys=True))
    return 0
if __name__=="__main__":raise SystemExit(main())
