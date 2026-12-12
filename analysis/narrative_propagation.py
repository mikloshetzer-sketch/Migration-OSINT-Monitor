"""V18.1: read-only lexical and shared-link propagation candidates."""
import argparse
import json
import sqlite3
import os
import tempfile
from collections import Counter, defaultdict, deque
from datetime import datetime, timezone, timedelta
from pathlib import Path
from statistics import median
from analysis.bot_coordination import normalize, as_utc, extract_embedded_urls

ROOT = Path(__file__).resolve().parents[1]

def analyze(rows, start='2026-06-01', hours=72, threshold=.85, now=None):
    now = now or datetime.now(timezone.utc)
    lower = as_utc(start)
    if lower is None or hours <= 0 or not 0 < threshold <= 1:
        raise ValueError('Invalid analysis parameters')
    quality = Counter(); posts = []; seen = set()
    for r in rows:
        quality['input_rows'] += 1
        t = as_utc(r['published_at'])
        if t is None or not lower <= t <= now:
            quality['excluded_timestamp'] += 1; continue
        if r['is_noise']:
            quality['excluded_noise'] += 1; continue
        p = str(r['source'] or '').lower(); pid = r['source_post_id']
        if not p or not pid or (p,pid) in seen:
            quality['excluded_identity'] += 1; continue
        seen.add((p,pid))
        n = normalize(r['text']); urls = extract_embedded_urls(r['text'])[0]
        if len(n)<45 and not urls:
            quality['excluded_short'] += 1; continue
        posts.append((t,p,n,urls,as_utc(r['first_collected_at'])))
    posts.sort(key=lambda x:x[0]); quality['eligible_posts']=len(posts)
    active=deque(); index=defaultdict(set); records={}; results=defaultdict(list); daily=Counter(); counts=Counter(); matched=set()
    for i,(t,p,n,urls,collected) in enumerate(posts):
        while active and t-posts[active[0]][0]>timedelta(hours=hours):
            j=active.popleft()
            for k in records.pop(j):
                index[k].discard(j)
                if not index[k]: del index[k]
        grams={n[k:k+3] for k in range(len(n)-2)} if len(n)>=45 else set()
        keys={('g',g) for g in grams}|{('u',u) for u in urls}
        candidates=Counter()
        for k in keys: candidates.update(index.get(k,()))
        for j in candidates:
            ot,op,on,ou,oc=posts[j]; kinds=[]
            if grams and n==on: kinds.append('exact_text')
            elif grams and len(on)>=45:
                og={on[k:k+3] for k in range(len(on)-2)}
                if len(grams & og)/len(grams | og)>=threshold: kinds.append('similar_text')
            if urls & ou: kinds.append('shared_url')
            if not kinds: continue
            matched.update((i,j)); lag=(t-ot).total_seconds()
            # Equal timestamps cannot establish a direction.
            direction=(op,p) if lag else tuple(sorted((op,p)))
            for kind in kinds:
                key=(kind,*direction,'ordered' if lag else 'simultaneous')
                results[key].append(lag); counts[kind]+=1
                daily[(t.date().isoformat(),kind)]+=1
        records[i]=keys; active.append(i)
        for k in keys:index[k].add(i)
    return {'schema_version':'1.0','analysis_version':'18.1','generated_at':now.isoformat(),'start_date':start,'window_hours':hours,'similarity_threshold':threshold,'quality':dict(quality),'matched_posts':len(matched),'pair_counts':dict(counts),'platform_pair_lags':[{'kind':k[0],'earlier_platform':k[1] if k[3]=='ordered' else None,'later_platform':k[2] if k[3]=='ordered' else None,'platforms':list(k[1:3]),'order':k[3],'pairs':len(v),'median_seconds':median(v),'minimum_seconds':min(v),'maximum_seconds':max(v)} for k,v in sorted(results.items())],'daily_pair_counts':[{'date':d,'kind':k,'pairs':v} for (d,k),v in sorted(daily.items())],'limitations':['Publication timestamps, not proven transmission.','Pair counts overlap across match types; not unique narratives.','Shared URL does not establish semantic equivalence.','No multilingual semantic matching yet.','Collection coverage is incomplete; no original-source attribution.','Collection timestamps are loaded but not used in V18.1 lag calculations.']}

def main():
    p=argparse.ArgumentParser(); p.add_argument('--db',type=Path,default=ROOT/'database/migration_osint_monitor.db');p.add_argument('--output',type=Path,default=ROOT/'narrative-propagation.json');p.add_argument('--start-date',default='2026-06-01');p.add_argument('--hours',type=int,default=72);p.add_argument('--threshold',type=float,default=.85);a=p.parse_args()
    with sqlite3.connect(a.db.resolve().as_uri()+'?mode=ro',uri=True) as db:
        db.row_factory=sqlite3.Row
        result=analyze(db.execute('SELECT source,source_post_id,text,published_at,first_collected_at,is_noise FROM collected_posts'),a.start_date,a.hours,a.threshold)
    a.output.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(dir=a.output.parent)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f:json.dump(result,f,ensure_ascii=False,indent=2,allow_nan=False)
        os.replace(tmp,a.output)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
    print(json.dumps(result['quality']), 'pairs:',result['pair_counts'])

if __name__=='__main__':main()
