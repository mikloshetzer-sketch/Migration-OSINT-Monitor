"""V18.6.1b: resumable embedding preparation; no public export."""
import argparse
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from analysis.narrative_store import NarrativeStore, digest
from analysis.narrative_similarity import MODEL
from analysis.bot_coordination import normalize, as_utc

ROOT = Path(__file__).resolve().parents[1]

def prepare(source, store, start, now):
    lower = as_utc(start)
    if lower is None: raise ValueError('Invalid start date')
    texts = {}
    keys = set()
    with sqlite3.connect(Path(source).resolve().as_uri()+'?mode=ro', uri=True) as db:
        db.row_factory = sqlite3.Row
        with store.transaction():
            for r in db.execute('SELECT source,source_post_id,text,published_at,first_collected_at,is_noise,language FROM collected_posts ORDER BY id'):
                t=as_utc(r['published_at']); p=str(r['source'] or '').strip().lower(); n=normalize(r['text'])
                if not t or not lower<=t<=now or r['is_noise'] or not p or not r['source_post_id'] or len(n)<45: continue
                k=digest([p,str(r['source_post_id'])])
                if k in keys: continue
                c=as_utc(r['first_collected_at'])
                k,f,_=store.upsert_post(p,r['source_post_id'],n,t.isoformat(),str(r['language'] or 'unknown').strip().lower() or 'unknown',c.isoformat() if c else None)
                keys.add(k); texts[f]=n
            if not keys: raise ValueError('No eligible posts; refusing empty snapshot')
    # Do not delete historical records on a potentially incomplete source snapshot.
    return texts,keys

def fill(store,texts,model_key,encoder_factory,batch=32):
    if batch<1: raise ValueError('Invalid batch size')
    missing=[(f,n) for f,n in texts.items() if store.get_embedding(f,model_key) is None]
    total=len(missing); print(f'[INFO] Unique texts: {len(texts)}; cached: {len(texts)-total}; missing: {total}',flush=True)
    if not total: return 0
    model=encoder_factory()
    for i in range(0,total,batch):
        chunk=missing[i:i+batch]
        vectors=model.encode([n for _,n in chunk],batch_size=batch,normalize_embeddings=True,show_progress_bar=False)
        if len(vectors)!=len(chunk): raise ValueError('Embedding count mismatch')
        with store.transaction():
            for (f,_),v in zip(chunk,vectors): store.put_embedding(f,model_key,v)
        done=min(i+batch,total)
        print(f'[INFO] Embeddings saved: {done}/{total} ({100*done/total:.1f}%)',flush=True)
    return total

def main():
    p=argparse.ArgumentParser(); p.add_argument('--db',type=Path,default=ROOT/'database/migration_osint_monitor.db'); p.add_argument('--store',type=Path,default=ROOT/'database/narrative_intelligence.db'); p.add_argument('--start-date',default='2026-06-01'); p.add_argument('--model',default=MODEL); p.add_argument('--revision',required=True); p.add_argument('--batch',type=int,default=32); a=p.parse_args()
    if not re.fullmatch('[0-9a-f]{40}',a.revision): p.error('--revision must be an immutable model commit SHA')
    if a.db.resolve()==a.store.resolve(): p.error('Source and store must differ')
    from importlib.metadata import version
    key=digest([a.model,a.revision,'normalize-v18.2','unit-float32',version('sentence-transformers'),version('transformers'),version('torch')])
    s=NarrativeStore(a.store)
    try:
        texts,keys=prepare(a.db,s,a.start_date,datetime.now(timezone.utc))
        print(f'[INFO] Eligible posts: {len(keys)}',flush=True)
        def factory():
            from sentence_transformers import SentenceTransformer
            return SentenceTransformer(a.model,revision=a.revision,device='cpu',trust_remote_code=False)
        fill(s,texts,key,factory,a.batch)
        print('[OK] Embedding preparation complete',flush=True)
    finally: s.close()

if __name__=='__main__': main()
