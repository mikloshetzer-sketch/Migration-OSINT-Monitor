"""V18.6.1c: checkpointed exact and semantic comparisons, private state only."""
import argparse
from bisect import bisect_left, bisect_right
from datetime import datetime, timezone
import numpy as np
from analysis.narrative_store import NarrativeStore, digest, DEFAULT_DB

def compare(store, keys, model_key, hours=72, threshold=.85):
    if hours <= 0 or not 0 < threshold <= 1: raise ValueError('Invalid parameters')
    # Scope is explicit: retain historical records, but compare only current eligible snapshot.
    rows = sorted((datetime.fromisoformat(t).timestamp(), k, f) for k,f,t in store.db.execute('SELECT post_key,fingerprint,published_at FROM processed_posts') if k in keys)
    if len(rows)!=len(keys): raise ValueError('Missing prepared posts')
    # Previously absent posts must become dirty when reintroduced. Use all stored posts
    # instead of a changing snapshot for comparisons; export scope is handled separately.
    rows = sorted((datetime.fromisoformat(t).timestamp(),k,f) for k,f,t in store.db.execute('SELECT post_key,fingerprint,published_at FROM processed_posts'))
    algorithm = digest(['exact-semantic-v1',model_key,hours,threshold])
    times=[r[0] for r in rows]; index={r[1]:i for i,r in enumerate(rows)}
    pending=store.pending(algorithm); dirty=set(pending)
    print(f'[INFO] Stored posts: {len(rows)}; pending: {len(pending)}',flush=True)
    if not pending: return {'algorithm_key':algorithm,'processed':0,'comparisons':0}
    vectors={}
    for _,_,f in rows:
        if f in vectors: continue
        v=store.get_embedding(f,model_key)
        if v is None: raise ValueError('Missing historical embedding; fill cache before comparison')
        a=np.asarray(v,dtype=np.float32); norm=np.linalg.norm(a)
        if not np.isfinite(norm) or norm<=0: raise ValueError('Invalid embedding')
        vectors[f]=a/norm
    matrix=np.stack([vectors[f] for _,_,f in rows]); comparisons=0
    for pos,k in enumerate(pending):
        i=index[k]; t,_,f=rows[i]; lo=bisect_left(times,t-hours*3600); hi=bisect_right(times,t+hours*3600)
        js=[j for j in range(lo,hi) if j!=i and not(rows[j][1] in dirty and j<i)]
        with store.transaction():
            if js:
                scores=matrix[js]@matrix[i]
                for j,score in zip(js,scores):
                    _,other,g=rows[j]
                    if f==g: store.put_pair(k,other,algorithm,'exact_text',1.)
                    elif score>=threshold: store.put_pair(k,other,algorithm,'semantic',min(1.,float(score)))
                comparisons+=len(js)
            store.mark_compared(k,algorithm)
        if (pos+1)%100==0 or pos+1==len(pending): print(f'[INFO] Compared {pos+1}/{len(pending)} ({100*(pos+1)/len(pending):.1f}%); pairs checked: {comparisons}',flush=True)
    return {'algorithm_key':algorithm,'processed':len(pending),'comparisons':comparisons}

def self_test():
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as d:
        s=NarrativeStore(Path(d)/'test.db'); keys=set()
        def add(i,text,h,v):
            with s.transaction():
                k,f,_=s.upsert_post('x',str(i),text,f'2026-06-01T{h:02}:00:00+00:00');s.put_embedding(f,'test',v);keys.add(k)
        add(1,'a',1,[1,0]);add(2,'b',2,[1,.1]);add(3,'c',3,[0,1]);assert compare(s,keys,'test')['comparisons']==3
        assert compare(s,keys,'test')['comparisons']==0
        add(4,'a',0,[1,0]);assert compare(s,keys,'test')['comparisons']==3
        assert s.db.execute('SELECT count(*) FROM matched_pairs').fetchone()[0]==3
        add(2,'changed',2,[0,1]);assert compare(s,keys,'test')['comparisons']==3
        assert s.db.execute('SELECT count(*) FROM matched_pairs').fetchone()[0]==2
        s.close()
    print('Incremental self-test PASS')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--self-test',action='store_true');p.add_argument('--store',default=DEFAULT_DB);p.add_argument('--model-key');p.add_argument('--hours',type=float,default=72);p.add_argument('--threshold',type=float,default=.85);a=p.parse_args()
    if a.self_test: self_test()
    elif not a.model_key: p.error('--model-key required')
    else:
        s=NarrativeStore(a.store)
        try: print(compare(s,{r[0] for r in s.db.execute('SELECT post_key FROM processed_posts')},a.model_key,a.hours,a.threshold))
        finally: s.close()
