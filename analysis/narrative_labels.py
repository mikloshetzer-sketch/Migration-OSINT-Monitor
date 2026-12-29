"""Existing narrative labels, V18.9: conservative hybrid theme voting.
Same cluster identities and timeline schema; only aggregate theme votes exported.
"""
import argparse
import hashlib
import json
import re
import sqlite3
from collections import Counter
from pathlib import Path
import numpy as np
from analysis.narrative_store import NarrativeStore, digest, DEFAULT_DB

ROOT = Path(__file__).resolve().parents[1]
# Preserve all production category IDs. Examples describe public discourse,
# not operational details, authors' beliefs, or factual determinations.
PROTOTYPES = {
    'migration_routes': (
        'Public reporting about aggregate migration flows and changes in international migration patterns.',
        'Research and public debate on migration trends, arrivals, departures and migration geography.',
        'Official statistics about movements of refugees and migrants between broad regions.'),
    'border_security': (
        'Public policy debate on immigration border management, border legislation and border governance.',
        'Public discussion of border protection policy, migration controls and their legal oversight.',
        'Debate on government border security policy in the context of migration.'),
    'human_smuggling': (
        'Public reporting about laws and policies against migrant smuggling and the exploitation of migrants.',
        'Public debate about preventing migrant smuggling and protecting affected people.',
        'Research about the social consequences of migrant smuggling and legal responses.'),
    'migration_policy': (
        'Government immigration policy, migration legislation, visa rules, asylum law and residence permits.',
        'Public debate on deportation policy, asylum reform and international migration agreements.',
        'Immigration regulation, refugee protection law and changes to legal migration policy.'),
    'humanitarian_situation': (
        'Humanitarian assistance and protection for refugees, displaced people and migrants.',
        'Public reporting on humanitarian crises affecting migrants and access to shelter, health and aid.',
        'Public debate about refugee welfare, humanitarian needs and assistance services.'),
    'security_related': (
        'Public debate about national security and geopolitical implications of migration policy.',
        'Public policy discussion of migration-related security risks and international cooperation.',
        'Public analysis of the political and security implications of migration at societal level.'),
    'pro_migration_messaging': (
        'Public debate in support of migrant inclusion, refugee rights and welcoming immigration policies.',
        'Public advocacy for equal treatment of immigrants and humanitarian protection of refugees.',
        'Discussion of arguments supporting immigration and the social integration of migrants.'),
    'anti_migration_messaging': (
        'Public debate advocating restrictions on immigration and opposing immigration policy.',
        'Public discussion of criticism of immigration, restrictive migration policies and arguments against immigration.',
        'News reporting about public opposition to migration and calls for reducing immigration.'),
    'verification_related': (
        'Public discussion of fact checking, media coverage and misinformation about immigration and refugees.',
        'Public debate about misleading claims in migration reporting and the verification of migration statistics.',
        'Media literacy discussion of migration-related information, rumours and fact checking.'),
    'human_trafficking': (
        'Public policy discussion of human trafficking, exploitation and support for trafficking victims.',
        'Public reporting on legislation against human trafficking and protection of affected people.',
        'Public debate about prevention of trafficking in persons and migrant exploitation.'),
}
SEMANTIC_MIN = .48
SEMANTIC_MARGIN = .055
RULE_MIN = .32
RULE_MARGIN = .015
MIN_SUPPORT = 2
MIN_FRACTION = .60
METHOD = 'hybrid_group_topic_v2'


def unit(v):
    a = np.asarray(v, dtype=np.float32)
    if a.ndim != 1 or not a.size or not np.isfinite(a).all():
        raise ValueError('Invalid semantic vector')
    n = float(np.linalg.norm(a))
    if not np.isfinite(n) or n <= 0:
        raise ValueError('Invalid semantic vector norm')
    return a / n


class TopicModel:
    def __init__(self, examples):
        if set(examples) != set(PROTOTYPES):
            raise ValueError('Topic prototypes do not match production IDs')
        self.keys = sorted(examples)
        self.centroids = np.stack([unit(np.mean(np.stack([unit(v) for v in examples[k]]), axis=0)) for k in self.keys])

    def vote(self, vector, rule_topics):
        if vector is None:
            return None
        a = unit(vector)
        if a.size != self.centroids.shape[1]:
            raise ValueError('Incompatible stored embedding dimensions')
        scores = self.centroids @ a
        order = np.argsort(-scores, kind='stable')
        best = self.keys[int(order[0])]
        top = float(scores[order[0]])
        margin = top - float(scores[order[1]])
        lexical = set(rule_topics) & set(self.keys)
        # Disagreement with a unique rule hit is not resolved by force.
        if len(lexical) == 1 and best not in lexical:
            return None
        if top >= SEMANTIC_MIN and margin >= SEMANTIC_MARGIN:
            return best
        if lexical == {best} and top >= RULE_MIN and margin >= RULE_MARGIN:
            return best
        return None


def choose_topic(votes, total):
    ranked = votes.most_common()
    if not ranked or total < MIN_SUPPORT:
        return 'uncategorized'
    key, n = ranked[0]
    if n < MIN_SUPPORT or n / total < MIN_FRACTION:
        return 'uncategorized'
    if len(ranked)>1 and ranked[1][1] == n:
        return 'uncategorized'
    return key


def label(store, algorithm, texts, classifier, rules_key, *,
          lexical_key, eligible, model_key, topic_model):
    scope = digest(['anchor-v1', algorithm])
    db = store.db
    if store.pending(algorithm):
        raise ValueError('Incomplete comparisons')
    groups = db.execute('SELECT cluster_id FROM narrative_clusters WHERE scope=? ORDER BY cluster_id',(scope,)).fetchall()
    db.execute('CREATE TABLE IF NOT EXISTS narrative_labels (scope TEXT, cluster_id TEXT, rules_key TEXT, payload TEXT NOT NULL, PRIMARY KEY(scope,cluster_id,rules_key))')
    db.commit()
    hits = misses = missing = 0
    before, after = Counter(), Counter()
    before_posts, after_posts = Counter(), Counter()
    eligible_total = vector_total = vote_total = 0
    # In-memory memo only. No individual semantic scores or labels saved/exported.
    memo = {}
    for i,(cid,) in enumerate(groups,1):
        counts = {k:Counter() for k in ('regions','topics','countries','keywords','platforms','languages')}
        rows = db.execute('SELECT p.post_key,p.fingerprint,p.platform,p.language FROM narrative_members m JOIN processed_posts p ON p.post_key=m.post_key WHERE m.scope=? AND m.cluster_id=?',(scope,cid)).fetchall()
        covered = 0
        old_votes = Counter()
        with store.transaction():
            for post_key,fp,platform,lang in rows:
                counts['platforms'][platform]+=1
                counts['languages'][lang or 'unknown']+=1
                data=store.get_classification(fp,lexical_key)
                if data is None:
                    if fp not in texts:
                        missing+=1
                        data={}
                    else:
                        data=classifier(texts[fp]); store.put_classification(fp,lexical_key,data); misses+=1
                        covered+=1
                else:
                    hits+=1
                    covered+=1
                for k in ('regions','countries','keywords'):
                    counts[k].update(set(data.get(k,[])))
                old_votes.update(set(data.get('topics',[])))
                # Only current, text-identical source records explicitly marked
                # non-noise and non-operational qualify for new theme voting.
                if eligible.get(post_key) != fp:
                    continue
                eligible_total += 1
                if fp not in memo:
                    v=store.get_embedding(fp,model_key)
                    if v is None:
                        memo[fp]=(False,None)
                    else:
                        memo[fp]=(True,topic_model.vote(v,data.get('topics',[])))
                valid,vote=memo[fp]
                vector_total+=int(valid)
                if vote is not None:
                    counts['topics'][vote]+=1
                    vote_total+=1
            old_topic=next(iter(sorted(old_votes,key=lambda k:(-old_votes[k],k))),'uncategorized')
            topic=choose_topic(counts['topics'],len(rows))
            before[old_topic]+=1; before_posts[old_topic]+=len(rows)
            after[topic]+=1; after_posts[topic]+=len(rows)
            # Do not publish category breakdowns for a group without consensus.
            if topic=='uncategorized':
                counts['topics'].clear()
            ranked={k:dict(sorted(v.items(),key=lambda x:(-x[1],x[0]))) for k,v in counts.items()}
            region=next(iter(ranked['regions']),'UNKNOWN')
            payload={'topic':topic,'region':region,'posts':len(rows),'classified_posts':covered,'counts':ranked,
                     'topic_method':METHOD}
            db.execute('INSERT OR REPLACE INTO narrative_labels VALUES(?,?,?,?)',(scope,cid,rules_key,json.dumps(payload,ensure_ascii=False)))
        if i%100==0 or i==len(groups):
            print(f'[INFO] Labels: {i}/{len(groups)}; cache hits: {hits}; new: {misses}',flush=True)
    with store.transaction():
        db.execute('DELETE FROM narrative_labels WHERE scope=? AND rules_key=? AND cluster_id NOT IN (SELECT cluster_id FROM narrative_clusters WHERE scope=?)',(scope,rules_key,scope))
    cats=sorted(PROTOTYPES)+['uncategorized']
    return {'clusters':len(groups),'cache_hits':hits,'new_classifications':misses,'missing_text_posts':missing,'rules_key':rules_key,
            'topic_method':METHOD,'topic_classification_validated':False,'eligible_grouped_posts':eligible_total,
            'compatible_vector_posts':vector_total,'theme_vote_posts':vote_total,
            'baseline_labeled_groups':len(groups)-before['uncategorized'],
            'hybrid_labeled_groups':len(groups)-after['uncategorized'],
            'categories':[{'id':k,'baseline_groups':before[k],'hybrid_groups':after[k],
                           'baseline_group_posts':before_posts[k],'hybrid_group_posts':after_posts[k]} for k in cats]}


def source_texts(path, normalize):
    texts={}
    eligible={}
    blocked=set()
    with sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True) as db:
        for platform,post_id,raw,noise,operational in db.execute(
            'SELECT source,source_post_id,text,is_noise,is_operational FROM collected_posts'):
            n=normalize(raw)
            fp=digest(n)
            if noise==0:
                texts[fp]=n
            p=str(platform or '').strip().lower()
            if not p or not post_id:
                continue
            k=digest([p,str(post_id)])
            if noise!=0 or operational!=0:
                blocked.add(k)
            elif k in eligible and eligible[k]!=fp:
                blocked.add(k)
            else:
                eligible[k]=fp
    for k in blocked:
        eligible.pop(k,None)
    return texts,eligible


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--store',type=Path,default=DEFAULT_DB)
    p.add_argument('--db',type=Path,default=ROOT/'database/migration_osint_monitor.db')
    p.add_argument('--algorithm-key',required=True)
    p.add_argument('--model-key',required=True)
    p.add_argument('--model-revision',required=True)
    a=p.parse_args()
    if a.store.resolve()==a.db.resolve(): raise ValueError('Source and store must differ')
    if not re.fullmatch('[0-9a-f]{40}',a.model_revision): p.error('Immutable model revision required')
    from importlib.metadata import version
    from analysis.narrative_similarity import MODEL
    from analysis.bot_coordination import normalize
    from analysis.intelligence_enrichment import IntelligenceEnrichment, normalize_enriched, COUNTRY_ALIASES
    import analysis.intelligence_enrichment as enrichment
    import analysis.bot_coordination as normalization
    expected=digest([MODEL,a.model_revision,'normalize-v18.2','unit-float32',version('sentence-transformers'),version('transformers'),version('torch')])
    if a.model_key!=expected or a.algorithm_key!=digest(['exact-semantic-v1',expected,72,.85]):
        raise ValueError('Model or matching scope mismatch; refusing incompatible vectors')
    rules=json.loads((ROOT/'analysis/intelligence_rules.json').read_text(encoding='utf-8'))
    engine=IntelligenceEnrichment(rules)
    if set(engine.rules['topics'])!=set(PROTOTYPES):
        raise ValueError('Production topic IDs changed')
    lexical_key=digest(['labels-v1',engine.rules,COUNTRY_ALIASES,hashlib.sha256(Path(enrichment.__file__).read_bytes()).hexdigest(),hashlib.sha256(Path(normalization.__file__).read_bytes()).hexdigest()])
    key=digest([METHOD,lexical_key,expected,PROTOTYPES,SEMANTIC_MIN,SEMANTIC_MARGIN,RULE_MIN,RULE_MARGIN,MIN_SUPPORT,MIN_FRACTION,hashlib.sha256(Path(__file__).read_bytes()).hexdigest()])
    def classify(text):
        data=engine.classify(text); normalized=normalize_enriched(text)
        data['keywords']=sorted({m.group(0) for pattern in list(engine.region_patterns.values())+list(engine.topic_patterns.values())+list(engine.country_patterns.values()) for m in pattern.finditer(normalized)})
        if not data['regions'] and data['global_context']: data['regions']=['GLOBAL']
        return data
    texts,eligible=source_texts(a.db,normalize)
    from sentence_transformers import SentenceTransformer
    model=SentenceTransformer(MODEL,revision=a.model_revision,device='cpu',trust_remote_code=False)
    flat=[normalize(t) for items in PROTOTYPES.values() for t in items]
    vectors=model.encode(flat,batch_size=32,normalize_embeddings=True,show_progress_bar=False)
    if len(vectors)!=len(flat): raise ValueError('Prototype embedding count mismatch')
    examples={}
    pos=0
    for k,items in PROTOTYPES.items():
        examples[k]=vectors[pos:pos+len(items)]
        pos+=len(items)
    s=NarrativeStore(a.store)
    try:
        print(json.dumps(label(s,a.algorithm_key,texts,classify,key,lexical_key=lexical_key,
            eligible=eligible,model_key=expected,topic_model=TopicModel(examples))),flush=True)
    finally:s.close()

if __name__=='__main__':main()

