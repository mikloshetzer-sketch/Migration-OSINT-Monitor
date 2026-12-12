"""V18.3: exact-text recurrence episodes, read-only aggregate export."""
import argparse
import json
import sqlite3
import os
import tempfile
from collections import Counter, defaultdict
from datetime import datetime, timezone, timedelta
from pathlib import Path
from statistics import median
from analysis.bot_coordination import normalize, as_utc

ROOT = Path(__file__).resolve().parents[1]
UNKNOWN = {'', 'unknown', 'und', 'none', 'n/a'}

def summarize(rows, start='2026-06-01', hours=72, now=None):
    now = now or datetime.now(timezone.utc)
    lower = as_utc(start)
    if lower is None or hours <= 0:
        raise ValueError('Invalid analysis parameters')
    groups = defaultdict(list)
    quality = Counter(); seen = set()
    for r in rows:
        quality['input_rows'] += 1
        t = as_utc(r['published_at']); p = str(r['source'] or '').strip().lower()
        key = (p, r['source_post_id']); n = normalize(r['text'])
        if not t or not lower <= t <= now or r['is_noise'] or not p or not key[1] or key in seen or len(n)<45:
            quality['excluded_rows'] += 1; continue
        seen.add(key); quality['eligible_posts'] += 1
        c = as_utc(r['first_collected_at'])
        if c is None or not t <= c <= now:
            c = None; quality['invalid_or_missing_collection_time'] += 1
        groups[n].append((t,p,str(r['language'] or '').strip().lower(),c))
    if not seen: raise ValueError('No eligible posts')
    episodes=[]; directions=defaultdict(list); first_platforms=Counter(); recurrence=Counter()
    def seconds(a,b): return (b-a).total_seconds()
    for items in groups.values():
        items.sort(key=lambda x:(x[0],x[1],x[2])); chunks=[]
        for item in items:
            if not chunks or seconds(chunks[-1][-1][0],item[0])>hours*3600:
                chunks.append([])
            chunks[-1].append(item)
        recurrence['repeated_text_groups'] += len(items)>1
        recurrence['groups_reappearing_after_gap'] += len(chunks)>1
        for chunk in chunks:
            if len(chunk)<2: continue
            t0=chunk[0][0]; platforms={}; languages={}; bins=Counter()
            for t,p,l,c in chunk:
                platforms.setdefault(p,t)
                if l not in UNKNOWN: languages.setdefault(l,t)
                bins[int(seconds(t0,t)//3600)]+=1
            first=sorted(p for p,t in platforms.items() if t==t0)
            first_platforms[first[0] if len(first)==1 else 'simultaneous']+=1
            cross=min((seconds(t0,t) for p,t in platforms.items() if p not in first),default=None)
            if len(first)>1: cross=0
            if len(first)==1:
                for p,t in platforms.items():
                    if p!=first[0]: directions[(first[0],p)].append(seconds(t0,t))
            lt=sorted(languages.values()); langlag=seconds(lt[0],lt[1]) if len(lt)>1 else None
            collected=sorted(x[3] for x in chunk if x[3] is not None)
            episodes.append({'first_published_at':t0.isoformat(),'last_published_at':chunk[-1][0].isoformat(),'posts':len(chunk),'platforms':sorted(platforms),'first_platforms':first,'platform_first_lag_seconds':{p:seconds(t0,t) for p,t in platforms.items()},'first_repeat_seconds':seconds(t0,chunk[1][0]),'first_cross_platform_seconds':cross,'first_cross_language_seconds':langlag,'observed_lifespan_seconds':seconds(t0,chunk[-1][0]),'peak_hour_offset':min(k for k,v in bins.items() if v==max(bins.values())),'peak_hour_posts':max(bins.values()),'hourly_posts':dict(sorted(bins.items())),'collection_time_complete':len(collected)==len(chunk),'first_detection_repeat_seconds':seconds(collected[0],collected[1]) if len(collected)==len(chunk) else None,'right_censored':seconds(chunk[-1][0],now)<hours*3600})
    def stats(key):
        v=[e[key] for e in episodes if e[key] is not None]
        return {'count':len(v),'median_seconds':median(v) if v else None,'min_seconds':min(v) if v else None,'max_seconds':max(v) if v else None}
    return {'schema_version':'1.0','analysis_version':'18.3','generated_at':now.isoformat(),'start_date':start,'episode_gap_hours':hours,'match_type':'exact_normalized_text','quality':dict(quality),'episode_count':len(episodes),'recurrence':dict(recurrence),'first_platform_counts':dict(first_platforms),'metrics':{k:stats(k) for k in ('first_repeat_seconds','first_cross_platform_seconds','first_cross_language_seconds','observed_lifespan_seconds','first_detection_repeat_seconds')},'platform_transitions':[{'earlier_platform':a,'later_platform':b,'episodes':len(v),'median_seconds':median(v)} for (a,b),v in sorted(directions.items())],'top_episodes':sorted(episodes,key=lambda e:(-e['posts'],e['first_published_at']))[:100],'limitations':['Exact normalized text only; semantic and URL aggregates cannot reconstruct groups.','Episodes split after inactivity gap, not fixed duration.','No author identity or raw text exported; repeated posts may be from same author.','First observed publication is not original source or proof of transmission.','Language labels are stored metadata, not validated translations.','Collection coverage incomplete; right censoring and missing early posts possible.','Top episodes limited to 100; metrics cover all repeated episodes.']}

def main():
    p=argparse.ArgumentParser(); p.add_argument('--db',type=Path,default=ROOT/'database/migration_osint_monitor.db');p.add_argument('--output',type=Path,default=ROOT/'narrative-lifecycle.json');p.add_argument('--start-date',default='2026-06-01');p.add_argument('--hours',type=int,default=72);a=p.parse_args()
    with sqlite3.connect(a.db.resolve().as_uri()+'?mode=ro',uri=True) as db:
        db.row_factory=sqlite3.Row
        result=summarize(db.execute('SELECT source,source_post_id,text,published_at,first_collected_at,is_noise,language FROM collected_posts'),a.start_date,a.hours)
    a.output.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(dir=a.output.parent)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f: json.dump(result,f,ensure_ascii=False,indent=2,allow_nan=False)
        os.replace(tmp,a.output)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
    print('Episodes:',result['episode_count'])

if __name__=='__main__': main()
