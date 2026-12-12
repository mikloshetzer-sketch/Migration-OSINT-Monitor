"""V18.4: full exact-text episode platform lag distributions, read-only."""
import argparse
import json
import os
import sqlite3
import tempfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from analysis.bot_coordination import normalize, as_utc

ROOT = Path(__file__).resolve().parents[1]
PLATFORMS = ('x', 'telegram', 'reddit', 'mastodon')

def stats(values):
    v = sorted(values)
    def q(p):
        if not v: return None
        i = (len(v)-1)*p; a = int(i)
        return v[a] + (v[min(a+1,len(v)-1)]-v[a])*(i-a)
    return dict(count=len(v), median_seconds=median(v) if v else None,
                p25_seconds=q(.25), p75_seconds=q(.75), p90_seconds=q(.9),
                lag_buckets={k:sum(lo <= x < hi for x in v) for k,lo,hi in
                    [('under_15m',0,900),('15m_to_1h',900,3600),('1h_to_6h',3600,21600),('6h_to_24h',21600,86400),('24h_plus',86400,float('inf'))]})

def analyze(rows, start='2026-06-01', hours=72, now=None):
    now = now or datetime.now(timezone.utc); lower = as_utc(start)
    if lower is None or hours <= 0 or lower > now: raise ValueError('Invalid period')
    groups=defaultdict(list); seen=set(); coverage=defaultdict(list); quality=Counter()
    for r in rows:
        quality['input_rows']+=1
        t=as_utc(r['published_at']); p=str(r['source'] or '').strip().lower(); key=(p,r['source_post_id']); n=normalize(r['text'])
        if not t or not lower<=t<=now or r['is_noise'] or p not in PLATFORMS or not key[1] or key in seen or len(n)<45:
            quality['excluded_rows']+=1; continue
        seen.add(key); coverage[p].append(t); quality['eligible_posts']+=1
        c=as_utc(r['first_collected_at']); c=c if c and t<=c<=now else None
        groups[n].append((t,p,c))
    if not seen: raise ValueError('No eligible posts')
    flows=defaultdict(list); detection=defaultdict(list); reverse=Counter(); origins=Counter(); opportunities=Counter(); ties=Counter(); counts=Counter()
    for items in groups.values():
        items.sort(key=lambda x:(x[0],x[1])); chunks=[]
        for item in items:
            if not chunks or (item[0]-chunks[-1][-1][0]).total_seconds()>hours*3600: chunks.append([])
            chunks[-1].append(item)
        for chunk in chunks:
            if len(chunk)<2: continue
            counts['repeated_episodes']+=1
            first={}; collected={}
            for t,p,c in chunk:
                first.setdefault(p,t)
                if c is not None: collected[p]=min(c,collected.get(p,c))
            if len(first)>1: counts['cross_platform_episodes']+=1
            t0=min(first.values()); initial=sorted(p for p,t in first.items() if t==t0)
            if len(initial)>1:
                origins['simultaneous']+=1
                for i,a in enumerate(initial):
                    for b in initial[i+1:]: ties[(a,b)]+=1
                continue
            a=initial[0]; origins[a]+=1; opportunities[a]+=1
            for b,t in first.items():
                if b==a: continue
                flows[a,b].append((t-t0).total_seconds())
                if all(c is not None for _,_,c in chunk):
                    lag=(collected[b]-collected[a]).total_seconds()
                    detection[a,b].append(lag); reverse[a,b]+=lag<0
    matrix=[]
    for a in PLATFORMS:
        for b in PLATFORMS:
            if a==b: continue
            v=flows[a,b]; d=detection[a,b]; denominator=opportunities[a]
            matrix.append(dict(earlier_platform=a,later_platform=b,**stats(v),origin_episodes=denominator,observed_destination_share=len(v)/denominator if denominator else None,complete_detection_episodes=len(d),median_signed_detection_seconds=median(d) if d else None,reversed_detection_order=reverse[a,b]))
    return dict(schema_version='1.0',analysis_version='18.4',generated_at=now.isoformat(),start_date=start,episode_gap_hours=hours,match_type='exact_normalized_text',quality=dict(quality),counts=dict(counts),first_platform_counts=dict(origins),platform_matrix=matrix,simultaneous_first_platforms=[dict(platforms=list(k),episodes=v) for k,v in sorted(ties.items())],coverage={p:dict(posts=len(coverage[p]),observed_days=len({t.date() for t in coverage[p]}),first_published_at=min(coverage[p]).isoformat() if coverage[p] else None,last_published_at=max(coverage[p]).isoformat() if coverage[p] else None) for p in PLATFORMS},limitations=['Exact normalized text only; not semantic narratives.','One observation per origin-destination per repeated episode; simultaneous origins excluded from directed matrix.','Publication order is not proof of transmission.','Destination share is conditional on observed repeated episodes, not population probability.','Coverage days are not proof of continuous collection.','Detection comparison uses complete valid collection timestamps only.','No raw text, identifiers or URLs exported.'])

def main():
    p=argparse.ArgumentParser(); p.add_argument('--db',type=Path,default=ROOT/'database/migration_osint_monitor.db'); p.add_argument('--output',type=Path,default=ROOT/'narrative-platform-flow.json'); p.add_argument('--start-date',default='2026-06-01'); p.add_argument('--hours',type=int,default=72); a=p.parse_args()
    with sqlite3.connect(a.db.resolve().as_uri()+'?mode=ro',uri=True) as db:
        db.row_factory=sqlite3.Row
        result=analyze(db.execute('SELECT source,source_post_id,text,published_at,first_collected_at,is_noise FROM collected_posts'),a.start_date,a.hours)
    a.output.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(dir=a.output.parent)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f: json.dump(result,f,ensure_ascii=False,indent=2,allow_nan=False)
        os.replace(tmp,a.output)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
    print(result['counts'])

if __name__=='__main__': main()
