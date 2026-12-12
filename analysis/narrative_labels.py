"""V18.6.3: cached rule-based candidate narrative labels, private state."""
import argparse
import json
import sqlite3
from collections import Counter
from pathlib import Path
from analysis.narrative_store import NarrativeStore, digest, DEFAULT_DB

ROOT = Path(__file__).resolve().parents[1]

def label(store, algorithm, texts, classifier, rules_key):
    scope = digest(['anchor-v1', algorithm])
    db = store.db
    if store.pending(algorithm):
        raise ValueError('Incomplete comparisons')
    groups = db.execute('SELECT cluster_id FROM narrative_clusters WHERE scope=? ORDER BY cluster_id',(scope,)).fetchall()
    db.execute('CREATE TABLE IF NOT EXISTS narrative_labels (scope TEXT, cluster_id TEXT, rules_key TEXT, payload TEXT NOT NULL, PRIMARY KEY(scope,cluster_id,rules_key))')
    db.commit()
    hits = misses = missing = 0
    for i,(cid,) in enumerate(groups,1):
        counts = {k:Counter() for k in ('regions','topics','countries','keywords','platforms','languages')}
        rows = db.execute('SELECT p.fingerprint,p.platform,p.language FROM narrative_members m JOIN processed_posts p ON p.post_key=m.post_key WHERE m.scope=? AND m.cluster_id=?',(scope,cid)).fetchall()
        covered = 0
        with store.transaction():
            for fp,platform,lang in rows:
                counts['platforms'][platform]+=1
                counts['languages'][lang or 'unknown']+=1
                data=store.get_classification(fp,rules_key)
                if data is None:
                    if fp not in texts:
                        missing+=1; continue
                    data=classifier(texts[fp]); store.put_classification(fp,rules_key,data); misses+=1
                else: hits+=1
                covered+=1
                for k in ('regions','topics','countries','keywords'):
                    counts[k].update(set(data.get(k,[])))
            ranked={k:dict(sorted(v.items(),key=lambda x:(-x[1],x[0]))) for k,v in counts.items()}
            # Labels are category codes, not inferred factual claims.
            topic=next(iter(ranked['topics']),'uncategorized')
            region=next(iter(ranked['regions']),'UNKNOWN')
            payload={'topic':topic,'region':region,'posts':len(rows),'classified_posts':covered,'counts':ranked}
            db.execute('INSERT OR REPLACE INTO narrative_labels VALUES(?,?,?,?)',(scope,cid,rules_key,json.dumps(payload,ensure_ascii=False)))
        if i%100==0 or i==len(groups): print(f'[INFO] Labels: {i}/{len(groups)}; cache hits: {hits}; new: {misses}',flush=True)
    with store.transaction():
        db.execute('DELETE FROM narrative_labels WHERE scope=? AND rules_key=? AND cluster_id NOT IN (SELECT cluster_id FROM narrative_clusters WHERE scope=?)',(scope,rules_key,scope))
    return {'clusters':len(groups),'cache_hits':hits,'new_classifications':misses,'missing_text_posts':missing,'rules_key':rules_key}

def main():
    p=argparse.ArgumentParser();p.add_argument('--store',type=Path,default=DEFAULT_DB);p.add_argument('--db',type=Path,default=ROOT/'database/migration_osint_monitor.db');p.add_argument('--algorithm-key',required=True);a=p.parse_args()
    if a.store.resolve()==a.db.resolve(): raise ValueError('Source and store must differ')
    from analysis.bot_coordination import normalize
    from analysis.intelligence_enrichment import IntelligenceEnrichment, normalize_enriched, COUNTRY_ALIASES
    import analysis.intelligence_enrichment as enrichment
    import analysis.bot_coordination as normalization
    import hashlib
    rules=json.loads((ROOT/'analysis/intelligence_rules.json').read_text(encoding='utf-8'))
    engine=IntelligenceEnrichment(rules)
    key=digest(['labels-v1',engine.rules,COUNTRY_ALIASES,hashlib.sha256(Path(enrichment.__file__).read_bytes()).hexdigest(),hashlib.sha256(Path(normalization.__file__).read_bytes()).hexdigest()])
    def classify(text):
        data=engine.classify(text); normalized=normalize_enriched(text)
        # Only curated rule phrases, never arbitrary raw excerpts or usernames.
        data['keywords']=sorted({m.group(0) for pattern in list(engine.region_patterns.values())+list(engine.topic_patterns.values())+list(engine.country_patterns.values()) for m in pattern.finditer(normalized)})
        if not data['regions'] and data['global_context']: data['regions']=['GLOBAL']
        return data
    texts={}
    with sqlite3.connect(a.db.resolve().as_uri()+'?mode=ro',uri=True) as db:
        for (raw,) in db.execute('SELECT text FROM collected_posts WHERE NOT is_noise'):
            n=normalize(raw);texts[digest(n)]=n
    s=NarrativeStore(a.store)
    try: print(json.dumps(label(s,a.algorithm_key,texts,classify,key)),flush=True)
    finally:s.close()

if __name__=='__main__':main()
