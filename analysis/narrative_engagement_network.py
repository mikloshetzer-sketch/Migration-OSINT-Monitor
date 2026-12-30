"""Aggregate engagement overlay for the existing narrative groups.
Read both existing SQLite snapshots; no new model, data collection or identifiers
in the public output. Counts from different platforms are not merged as events.
"""
import argparse
import json
import sqlite3
from collections import defaultdict, Counter
from contextlib import closing
from pathlib import Path
from datetime import datetime, timezone, date, timedelta
from analysis.narrative_store import digest
from analysis.mastodon_native_metadata import status_key

PLATFORMS=("x","reddit","mastodon","telegram","facebook")
TOPICS={"human_trafficking","migration_routes","migration_policy","anti_migration_messaging",
        "pro_migration_messaging","border_security","human_smuggling","verification_related",
        "humanitarian_situation","security_related"}
MIN_CELL=5
METRICS=("shares","quotes","replies","reactions","views")
KINDS=("share","quote","reply","reported_reference")


def dbopen(path):
    return sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro",uri=True)


def hide(n):
    return None if 0<n<MIN_CELL else n


def day(raw):
    try:
        v=datetime.fromisoformat(str(raw).replace("Z","+00:00"))
        if v.tzinfo is None:v=v.replace(tzinfo=timezone.utc)
        return v.astimezone(timezone.utc).date().isoformat()
    except (ValueError,TypeError):
        return None


def number(v):
    return v if type(v) is int and 0<=v<=2**53-1 else None


def source_data(db):
    posts={}
    mast={}
    ambiguous=set()
    for platform,ident,url,published in db.execute("""SELECT lower(trim(source)),source_post_id,url,published_at
       FROM collected_posts WHERE is_noise=0 AND is_operational=0"""):
        if platform not in PLATFORMS or not ident or not day(published):continue
        k=digest([platform,str(ident)])
        if k in posts:
            ambiguous.add(k)
            continue
        posts[k]={"platform":platform,"day":day(published),"metrics":{},"meta":False,"links":[]}
        if platform=="mastodon":
            pair=status_key(url)
            if pair and str(ident)=="mastodon_"+pair[1]:
                mast[pair]=k
    for k in ambiguous:posts.pop(k,None)
    mast={p:k for p,k in mast.items() if k in posts}
    return posts,mast


def attach_metadata(db,posts,mast):
    tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    def key(platform,ident):
        return digest([platform,str(ident)])
    def metric(k,vals):
        if k not in posts:return
        posts[k]["meta"]=True
        posts[k]["metrics"].update({field:v for field,raw in vals.items() if (v:=number(raw)) is not None})
    def link(k,kind,target):
        if k in posts and kind in KINDS and k!=target:
            posts[k]["meta"]=True
            entry=(kind,target)
            if entry not in posts[k]["links"]:posts[k]["links"].append(entry)
    if "native_x_post_v1" in tables:
        for ident,s,q,r,likes,views in db.execute("""SELECT source_post_id,retweet_count,quote_count,reply_count,like_count,impression_count FROM native_x_post_v1"""):
            metric(key("x",ident),dict(shares=s,quotes=q,replies=r,reactions=likes,views=views))
    if "native_x_reference_v1" in tables:
        kinds={"retweeted":"share","quoted":"quote","replied_to":"reply"}
        for ident,kind,target in db.execute("SELECT source_post_id,relation_type,referenced_post_id FROM native_x_reference_v1"):
            if kind in kinds:link(key("x",ident),kinds[kind],key("x",target))
    if "native_mastodon_post_v1" in tables:
        for host,sid,ident,s,r,f,q in db.execute("""SELECT instance,status_id,source_post_id,reblogs_count,replies_count,favourites_count,quotes_count FROM native_mastodon_post_v1"""):
            k=mast.get((host,sid))
            if k==key("mastodon",ident):metric(k,dict(shares=s,replies=r,reactions=f,quotes=q))
    if "native_mastodon_reference_v1" in tables:
        kinds={"boost":"share","reply":"reply"}
        for host,sid,kind,target in db.execute("SELECT instance,status_id,relation_type,target_local_id FROM native_mastodon_reference_v1"):
            if kind in kinds and (host,sid) in mast:
                # A target is a status on the same instance, not a person.
                link(mast[(host,sid)],kinds[kind],mast.get((host,target),digest(["unresolved-mastodon",host,target])))
    if "native_telegram_post_v1" in tables:
        for ident,v,s in db.execute("SELECT source_post_id,views,forwards FROM native_telegram_post_v1"):
            metric(key("telegram",ident),dict(views=v,shares=s))
    if "native_telegram_reference_v1" in tables:
        kinds={"forward":"share","reply":"reply"}
        for ident,kind,target in db.execute("SELECT source_post_id,relation_type,referenced_post_id FROM native_telegram_reference_v1"):
            if kind in kinds:link(key("telegram",ident),kinds[kind],key("telegram",target))
    if "inoreader_facebook_metadata_v1" in tables:
        for ident,s,r,target in db.execute("SELECT source_post_id,reported_share_count,reported_reaction_count,reported_original_post_id FROM inoreader_facebook_metadata_v1"):
            k=key("facebook",ident)
            if s is not None or r is not None or target:metric(k,dict(shares=s,reactions=r))
            if target:link(k,"reported_reference",key("facebook",target))


def aggregate(keys,posts,groups):
    by=defaultdict(list)
    daily=defaultdict(Counter)
    for k in keys:
        p=posts[k];by[p["platform"]].append(p)
        daily[p["day"]]["posts"]+=1
        if p["meta"]:daily[p["day"]]["metadata_posts"]+=1
    platforms={}
    for name in PLATFORMS:
        members=by[name]
        metrics={}
        for field in METRICS:
            vals=[p["metrics"][field] for p in members if field in p["metrics"]]
            total=sum(vals)
            metrics[field]={"observed_posts":hide(len(vals)),"total":total if len(vals)>=MIN_CELL and total<=2**53-1 else None}
        refs={}
        for kind in KINDS:
            links=[(a,b) for p in members for a,b in p["links"] if a==kind]
            refs[kind]={"observed_links":hide(len(links)),
                "within_scope_links":hide(sum(b in keys for _,b in links)),
                "observed_posts":hide(sum(any(a==kind for a,_ in p["links"]) for p in members))}
        platforms[name]={"posts":len(members),"metadata_posts":hide(sum(p["meta"] for p in members)),
                         "metrics":metrics,"references":refs}
    dates=[]
    if daily:
        start=date.fromisoformat(min(daily)); end=date.fromisoformat(max(daily))
        if (end-start).days>3660: raise ValueError("Unexpected publication span")
        dates=[(start+timedelta(days=i)).isoformat() for i in range((end-start).days+1)]
    return {"posts":len(keys),"groups":groups,"metadata_posts":hide(sum(posts[k]["meta"] for k in keys)),
            "platforms":platforms,"daily":[{"date":d,"posts":daily[d]["posts"],"metadata_posts":hide(daily[d]["metadata_posts"])}
                for d in dates]}


def build(source,state,timeline,algorithm):
    scope=digest(["anchor-v1",algorithm])
    with closing(dbopen(source)) as db,closing(dbopen(state)) as st:
        posts,mast=source_data(db)
        attach_metadata(db,posts,mast)
        groups={str(n["narrative_id"]):n for n in timeline["timelines"]}
        known={r[0] for r in st.execute("SELECT cluster_id FROM narrative_clusters WHERE scope=?",(scope,))}
        if known!=set(groups):raise ValueError("Timeline and narrative-state groups differ")
        members=defaultdict(set)
        for cid,k in st.execute("SELECT cluster_id,post_key FROM narrative_members WHERE scope=?",(scope,)):
            if cid in groups and k in posts:members[cid].add(k)
        topics=defaultdict(set);group_counts=Counter()
        for cid,n in groups.items():
            topic=(n.get("label") or {}).get("topic")
            if topic not in TOPICS:continue
            if members[cid]:
                topics[topic].update(members[cid]);group_counts[topic]+=1
        # The union avoids double counting any overlapping candidate groups.
        all_keys=set().union(*topics.values())
        result={"method":"existing_narrative_engagement_v1","minimum_cell":MIN_CELL,
            "source_timeline_generated_at":timeline["generated_at"],"scope":"classified_existing_groups_non_noise_non_operational",
            "classified":aggregate(all_keys,posts,sum(group_counts.values())),
            "topics":{t:aggregate(ks,posts,group_counts[t]) for t,ks in sorted(topics.items()) if len(ks)>=MIN_CELL},
            "limitations":["Publication dates are post dates, not dates of individual reactions or shares.",
              "Metrics are latest stored per-post snapshots; do not sum across platforms or treat counts as share edges.",
              "Facebook fields are provider-reported candidates, not independently verified.",
              "No new comment texts or stance classification. Missing metadata is not evidence of no activity.",
              "Counts 1–4 are suppressed; historical narrative graph remains unchanged."]}
        return result


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--source",type=Path,default=Path("database/migration_osint_monitor.db"))
    p.add_argument("--state",required=True,type=Path)
    p.add_argument("--timeline",required=True,type=Path)
    p.add_argument("--algorithm-key",required=True)
    a=p.parse_args()
    if a.timeline.resolve() in (a.source.resolve(),a.state.resolve()):p.error("Invalid output")
    data=json.loads(a.timeline.read_text(encoding="utf-8"))
    data["engagement_network"]=build(a.source,a.state,data,a.algorithm_key)
    tmp=a.timeline.with_suffix(".engagement.tmp")
    tmp.write_text(json.dumps(data,ensure_ascii=False,allow_nan=False),encoding="utf-8");tmp.replace(a.timeline)
    e=data["engagement_network"]
    print("NARRATIVE_ENGAGEMENT_NETWORK",json.dumps({"topics":len(e["topics"]),"classified_posts":e["classified"]["posts"],"metadata_posts":e["classified"]["metadata_posts"]},sort_keys=True))

if __name__=="__main__":main()
