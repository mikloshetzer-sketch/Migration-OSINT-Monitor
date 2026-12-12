"""V18.6.2: deterministic anchor-based candidate groups from saved edges."""
import argparse
import json
from collections import defaultdict, Counter
from pathlib import Path
from datetime import datetime
from analysis.narrative_store import NarrativeStore, digest, DEFAULT_DB

def build(store, algorithm):
    db=store.db
    posts={k:(t,p,l) for k,t,p,l in db.execute('SELECT post_key,published_at,platform,language FROM processed_posts')}
    if store.pending(algorithm): raise ValueError('Comparison incomplete')
    if not posts: raise ValueError('Empty store')
    adj=defaultdict(dict)
    for a,b,score in db.execute('SELECT left_key,right_key,max(score) FROM matched_pairs WHERE algorithm_key=? GROUP BY left_key,right_key',(algorithm,)):
        adj[a][b]=score; adj[b][a]=score
    order=sorted(adj,key=lambda k:(datetime.fromisoformat(posts[k][0]),k))
    assigned=set(); groups=[]
    for anchor in order:
        if anchor in assigned: continue
        members=[anchor]+sorted((k for k in adj[anchor] if k not in assigned),key=lambda k:(datetime.fromisoformat(posts[k][0]),k))
        if len(members)<2: continue
        assigned.update(members)
        groups.append((anchor,members))
    scope=digest(['anchor-v1',algorithm])
    db.executescript('''CREATE TABLE IF NOT EXISTS narrative_clusters (scope TEXT, cluster_id TEXT, anchor_key TEXT, PRIMARY KEY(scope,cluster_id));
    CREATE TABLE IF NOT EXISTS narrative_members (scope TEXT,cluster_id TEXT,post_key TEXT,PRIMARY KEY(scope,post_key));''')
    with store.transaction():
        db.execute('DELETE FROM narrative_members WHERE scope=?',(scope,)); db.execute('DELETE FROM narrative_clusters WHERE scope=?',(scope,))
        for anchor,members in groups:
            cid=digest([scope,anchor]); db.execute('INSERT INTO narrative_clusters VALUES(?,?,?)',(scope,cid,anchor))
            db.executemany('INSERT INTO narrative_members VALUES(?,?,?)',((scope,cid,k) for k in members))
    result={'analysis_version':'18.6.2','clusters':len(groups),'grouped_posts':len(assigned),'eligible_posts':len(posts),'cross_platform_clusters':sum(len({posts[k][1] for k in m})>1 for _,m in groups),'size_distribution':dict(Counter(len(m) for _,m in groups)),'limitations':['Anchor similarity is not proof of shared claims or transmission.','Groups rebuilt from stored edges; earlier arrivals can change anchor and ID.','No semantic vectors recalculated.']}
    return result

def self_test():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        s=NarrativeStore(Path(d)/'test.db'); keys=[]
        with s.transaction():
            for i in range(4):
                k,_,_=s.upsert_post('x' if i%2 else 'reddit',str(i),str(i),f'2026-06-01T0{i}:00:00+00:00');keys.append(k);s.mark_compared(k,'test')
            for a,b in zip(keys,keys[1:]):s.put_pair(a,b,'test','semantic',.9)
        r=build(s,'test');assert r['clusters']==2 and r['grouped_posts']==4
        assert build(s,'test')==r
        s.close()
    print('Cluster self-test PASS')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--store',type=Path,default=DEFAULT_DB);p.add_argument('--algorithm-key');p.add_argument('--self-test',action='store_true');a=p.parse_args()
    if a.self_test:self_test()
    elif not a.algorithm_key:p.error('--algorithm-key required')
    else:
        s=NarrativeStore(a.store)
        try:print(json.dumps(build(s,a.algorithm_key),ensure_ascii=False),flush=True)
        finally:s.close()
