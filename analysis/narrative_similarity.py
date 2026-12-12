"""V18.2: multilingual semantic candidate pairs, read-only, aggregate export."""
import argparse
import json
import os
import sqlite3
import tempfile
from collections import Counter, defaultdict
from datetime import datetime, timezone, timedelta
from pathlib import Path
from statistics import median
import numpy as np
from analysis.bot_coordination import as_utc, normalize

ROOT = Path(__file__).resolve().parents[1]
MODEL = 'sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2'

def prepare(rows, start, now):
    lower = as_utc(start)
    if lower is None: raise ValueError('Invalid start date')
    posts, seen, quality = [], set(), Counter()
    for r in rows:
        quality['input_rows'] += 1
        t = as_utc(r['published_at'])
        p = str(r['source'] or '').strip().lower()
        key = (p, r['source_post_id'])
        n = normalize(r['text'])
        if t is None or not lower <= t <= now:
            quality['excluded_timestamp'] += 1; continue
        if r['is_noise'] or not p or not key[1] or key in seen or len(n)<45:
            quality['excluded_other'] += 1; continue
        seen.add(key)
        lang = str(r['language'] or 'unknown').strip().lower() or 'unknown'
        posts.append((t,p,lang,n,as_utc(r['first_collected_at'])))
    posts.sort(key=lambda x:x[0]); quality['eligible_posts']=len(posts)
    return posts, dict(quality)

def compare(posts, vectors, hours=72, threshold=.85, block=128):
    if hours<=0 or not 0<threshold<=1 or block<1: raise ValueError('Invalid parameters')
    vectors=np.asarray(vectors,dtype=np.float32)
    if vectors.ndim!=2 or len(vectors)!=len(posts) or not np.isfinite(vectors).all(): raise ValueError('Invalid embeddings')
    norms=np.linalg.norm(vectors,axis=1)
    if np.any(norms==0): raise ValueError('Zero embedding')
    vectors=vectors/norms[:,None]
    times=np.array([p[0].timestamp() for p in posts]); counts=Counter(); groups=defaultdict(list); daily=Counter(); matched=set(); collection_lags=[]
    for a in range(0,len(posts),block):
        b=min(a+block,len(posts)); lo=int(np.searchsorted(times,times[a]-hours*3600))
        scores=vectors[a:b]@vectors[lo:b].T
        for i in range(a,b):
            for j in np.flatnonzero(scores[i-a]>=threshold)+lo:
                if j>=i or times[i]-times[j]>hours*3600: continue
                t,p,l,n,c=posts[i]; ot,op,ol,on,oc=posts[j]
                if n==on: continue  # lexical exact matches already counted by V18.1
                lag=(t-ot).total_seconds(); order='ordered' if lag else 'simultaneous'
                pair=(op,p) if lag else tuple(sorted((op,p)))
                groups[(*pair,order)].append(lag); matched.update((i,int(j)))
                counts['semantic_pairs']+=1; counts['cross_platform_pairs']+=p!=op
                known=l not in ('unknown','und','none','n/a') and ol not in ('unknown','und','none','n/a')
                counts['known_language_pairs']+=known
                counts['cross_language_pairs']+=known and l!=ol
                daily[t.date().isoformat()]+=1
                if c and oc and c>=t and oc>=ot: collection_lags.append((c-oc).total_seconds())
    return {'pair_counts':dict(counts),'matched_posts':len(matched),'platform_pair_lags':[{'platforms':list(k[:2]),'order':k[2],'earlier_platform':k[0] if k[2]=='ordered' else None,'later_platform':k[1] if k[2]=='ordered' else None,'pairs':len(v),'median_seconds':median(v),'minimum_seconds':min(v),'maximum_seconds':max(v)} for k,v in sorted(groups.items())],'daily_pair_counts':dict(sorted(daily.items())),'collection_time_comparison':{'pairs':len(collection_lags),'median_signed_seconds':median(collection_lags) if collection_lags else None,'reverse_detection_order_pairs':sum(x<0 for x in collection_lags)}}

def main():
    p=argparse.ArgumentParser(); p.add_argument('--db',type=Path,default=ROOT/'database/migration_osint_monitor.db');p.add_argument('--output',type=Path,default=ROOT/'narrative-semantic.json');p.add_argument('--start-date',default='2026-06-01');p.add_argument('--hours',type=int,default=72);p.add_argument('--threshold',type=float,default=.85);p.add_argument('--model',default=MODEL);p.add_argument('--revision',default=None);a=p.parse_args()
    now=datetime.now(timezone.utc)
    with sqlite3.connect(a.db.resolve().as_uri()+'?mode=ro',uri=True) as db:
        db.row_factory=sqlite3.Row
        posts,quality=prepare(db.execute('SELECT source,source_post_id,text,published_at,first_collected_at,is_noise,language FROM collected_posts'),a.start_date,now)
    if not posts: raise ValueError('No eligible posts; refusing empty export')
    from sentence_transformers import SentenceTransformer
    model=SentenceTransformer(a.model,revision=a.revision,device='cpu',trust_remote_code=False)
    vectors=model.encode([x[3] for x in posts],batch_size=32,normalize_embeddings=True,show_progress_bar=False)
    result=compare(posts,vectors,a.hours,a.threshold)
    result.update(schema_version='1.0',analysis_version='18.2',generated_at=now.isoformat(),start_date=a.start_date,window_hours=a.hours,similarity_threshold=a.threshold,model=a.model,model_revision=a.revision,quality=quality,limitations=['Semantic similarity is not proof of identical claims or transmission.','Exact normalized duplicates excluded; near-text pairs may overlap V18.1.','Stored language labels only; unknown labels excluded from cross-language counts.','Long texts may be truncated by model tokenizer.','Incomplete collection coverage; publication order is not original source attribution.','Collection lag is signed relative to publication order.','Threshold requires human validation.'])
    a.output.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(dir=a.output.parent)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f: json.dump(result,f,ensure_ascii=False,indent=2,allow_nan=False)
        os.replace(tmp,a.output)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
    print(json.dumps(quality),result['pair_counts'])

if __name__=='__main__': main()
