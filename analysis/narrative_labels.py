"""Existing narrative labels, V19: full-corpus theme voting before grouping.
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
EXTRA_REFERENCES = {
    'migration_routes': ('Migration statistics and changes in overall refugee arrivals.', 'Tendencias y estadísticas generales de migración internacional.'),
    'border_security': ('Immigration border governance and border control laws.', 'Politique publique de contrôle des frontières et immigration.'),
    'human_smuggling': ('Laws against migrant smuggling and protection of affected migrants.', 'مكافحة تهريب المهاجرين وحماية الضحايا'),
    'migration_policy': ('Immigration law, asylum applications, visas, deportation policy and residence permits.', 'Política migratoria, derecho de asilo y regulación de la inmigración.', 'миграционная политика, законодательство и право на убежище'),
    'humanitarian_situation': ('Help, healthcare and humanitarian assistance for refugees and displaced people.', 'Aide humanitaire et protection des réfugiés.', 'المساعدات الإنسانية وحماية اللاجئين'),
    'security_related': ('Geopolitical and national security implications of migration policy.', 'Геополитика и общественная дискуссия о миграционной политике и безопасности'),
    'pro_migration_messaging': ('Public arguments supporting refugee rights and welcoming immigrants.', 'Débat public en faveur de l accueil et des droits des migrants.'),
    'anti_migration_messaging': ('Public arguments supporting tighter immigration restrictions.', 'Debate público a favor de restricciones a la inmigración.'),
    'verification_related': ('Fact checking and verification of claims in migration news.', 'Verificación de información y desinformación sobre migración.'),
    'human_trafficking': ('Human trafficking prevention, legal accountability and victim support.', 'مكافحة الاتجار بالبشر ودعم الضحايا'),
}
PROTOTYPES = {k: v + EXTRA_REFERENCES[k] for k,v in PROTOTYPES.items()}
SEMANTIC_MIN = .42
SEMANTIC_MARGIN = .045
RULE_MIN = .32
RULE_MARGIN = .015
MIN_SUPPORT = 2
MIN_FRACTION = .50
METHOD = 'hybrid_corpus_topic_v3'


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
        self.matrix = np.stack([unit(v) for k in self.keys for v in examples[k]])
        self.splits = np.cumsum([len(examples[k]) for k in self.keys])[:-1]

    def decide(self, vector, rule_topics):
        if vector is None:
            return None, 'missing_vector'
        a = unit(vector)
        if a.size != self.matrix.shape[1]:
            raise ValueError('Incompatible stored embedding dimensions')
        scores = np.array([max(v) for v in np.split(self.matrix @ a, self.splits)])
        order = np.argsort(-scores, kind='stable')
        best = self.keys[int(order[0])]
        top = float(scores[order[0]])
        margin = top - float(scores[order[1]])
        lexical = set(rule_topics) & set(self.keys)
        strong = top >= SEMANTIC_MIN and margin >= SEMANTIC_MARGIN
        if strong and lexical and best not in lexical:
            return None, 'conflicting_evidence'
        if len(lexical)==1:
            # Preserve the existing unique lexical candidate, with separately
            # reported evidence quality; not verified truth or author intent.
            winner=next(iter(lexical))
            if best==winner and top>=RULE_MIN and margin>=RULE_MARGIN:
                return winner,'corroborated'
            return winner,'rule_only'
        if strong and (not lexical or best in lexical):
            return best,'semantic_only' if not lexical else 'corroborated'
        return None,'uncertain'

    def vote(self, vector, rule_topics):
        return self.decide(vector,rule_topics)[0]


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


def classify_corpus(store, texts, classifier, lexical_key, eligible, model_key, topic_model):
    """Classify current eligible records using existing cached vectors.
    Per-text results stay in memory only, then feed the existing group labeler.
    """
    processed=dict(store.db.execute('SELECT post_key,fingerprint FROM processed_posts'))
    memo={}
    counts=Counter()
    bases=Counter()
    baseline=Counter()
    coverage=Counter()
    hits=misses=0
    with store.transaction():
        for k,fp in eligible.items():
            current=processed.get(k)
            if current is None:
                coverage['missing_processed']+=1
                continue
            if current!=fp:
                coverage['changed_text']+=1
                continue
            coverage['matching_processed']+=1
            if fp not in memo:
                vector=store.get_embedding(fp,model_key)
                if vector is None:
                    memo[fp]=(False,None,'missing_vector',None)
                else:
                    data=store.get_classification(fp,lexical_key)
                    if data is None:
                        data=classifier(texts[fp]);store.put_classification(fp,lexical_key,data);misses+=1
                    else:
                        hits+=1
                    lexical=set(data.get('topics',[])) & set(PROTOTYPES)
                    vote,basis=topic_model.decide(vector,lexical)
                    memo[fp]=(True,vote,basis,next(iter(lexical)) if len(lexical)==1 else None)
            valid,topic,basis,old=memo[fp]
            if not valid:
                coverage['missing_vector']+=1
                continue
            coverage['compatible_vector']+=1
            counts[topic or 'uncategorized']+=1
            baseline[old or 'uncategorized']+=1
            bases[basis]+=1
    total=coverage['compatible_vector']
    result={'method':METHOD,'classification_validated':False,'source_eligible_keys':len(eligible),
        'matching_processed':coverage['matching_processed'],'not_processed':coverage['missing_processed'],
        'changed_text':coverage['changed_text'],'missing_vector':coverage['missing_vector'],
        'compatible_vector_posts':total,'classified':total-counts['uncategorized'],
        'unclassified_with_vector':counts['uncategorized'],'unique_eligible_texts_evaluated':len(memo),
        'baseline_unique_rule_classified':total-baseline['uncategorized'],
        'evidence_counts':dict(bases),'lexical_cache_hits':hits,'lexical_cache_misses':misses,
        'categories':[{'id':k,'records':counts[k],'baseline_unique_rule_records':baseline[k]}
                      for k in sorted(PROTOTYPES)+['uncategorized']],
        'limitations':['Theme categories, not individual intent or verified claims. Rule-only and semantic-only candidates are not validated.',
        'Only current non-noise, non-operational records with matching cached vector evaluated; no per-post results exported.',
        'Counts cover stored post records, not unique stories. Group construction remains unchanged to preserve IDs.']}
    assert sum(counts.values())==total
    assert total+coverage['missing_vector']==coverage['matching_processed']
    assert coverage['matching_processed']+coverage['missing_processed']+coverage['changed_text']==len(eligible)
    return memo,result


def add_group_coverage(store, algorithm, eligible, memo, summary):
    scope=digest(['anchor-v1',algorithm])
    grouped=Counter()
    for k,fp in store.db.execute(
        'SELECT p.post_key,p.fingerprint FROM narrative_members m JOIN processed_posts p ON p.post_key=m.post_key WHERE m.scope=?',(scope,)):
        if eligible.get(k)!=fp or fp not in memo:
            continue
        valid,topic,_,_=memo[fp]
        if valid:
            grouped[topic or 'uncategorized']+=1
    for cat in summary['categories']:
        cat['grouped_records']=grouped[cat['id']]
        cat['ungrouped_records']=cat['records']-cat['grouped_records']
        assert cat['ungrouped_records']>=0
    summary['grouped_classified']=sum(c['grouped_records'] for c in summary['categories'] if c['id']!='uncategorized')
    summary['ungrouped_classified']=summary['classified']-summary['grouped_classified']
    return summary


def label(store, algorithm, texts, classifier, rules_key, *,
          lexical_key, eligible, model_key, topic_model, corpus_memo=None):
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
    memo = {} if corpus_memo is None else corpus_memo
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
                        memo[fp]=(False,None,'missing_vector',None)
                    else:
                        vote,basis=topic_model.decide(v,data.get('topics',[]))
                        memo[fp]=(True,vote,basis,None)
                valid,vote,_,_=memo[fp]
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
                     'topic_method':METHOD,'legacy_topic_candidate':old_topic}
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


def corpus_semantic_focus(store, algorithm, eligible, memo, model_key, focus_model, corpus, source_rows=None):
    """Apply the existing public-theme focus probe to all current compatible vectors.
    Per-text decisions stay in a transient memo; only aggregate counts are exported.
    Never change classifications, cluster membership, or the source DB.
    """
    from analysis.narrative_ai_context import CUES
    expected=corpus['compatible_vector_posts']
    base={'method':'corpus_semantic_focus_v1','status':'unavailable',
          'stored_source_rows':source_rows,'eligible_source_keys':corpus['source_eligible_keys'],
          'compatible_vector_posts':expected,'classification_validated':False,
          'per_post_results_exported':False,'external_ai_text_requests':False}
    if focus_model is None:
        return base,{}
    scope=digest(['anchor-v1',algorithm])
    grouped={k for (k,) in store.db.execute('SELECT DISTINCT post_key FROM narrative_members WHERE scope=?',(scope,))}
    ids=sorted(PROTOTYPES)+['uncategorized']
    categories={k:Counter() for k in ids}
    focuses={k:Counter() for k in CUES}
    total=Counter()
    focus_memo={}
    for key,fp in store.db.execute('SELECT post_key,fingerprint FROM processed_posts'):
        if eligible.get(key)!=fp or fp not in memo:
            continue
        valid,topic,_,_=memo[fp]
        if not valid:
            continue
        topic=topic if topic in PROTOTYPES else 'uncategorized'
        if fp not in focus_memo:
            v=store.get_embedding(fp,model_key)
            if v is None:
                raise ValueError('Missing previously verified vector')
            focus_memo[fp]=focus_model.decide(v)
        focus=focus_memo[fp]
        if focus is not None and focus not in CUES:
            raise ValueError('Unknown focus ID')
        member=key in grouped
        cohort='grouped' if member else 'ungrouped'
        # Alternative focus is a candidate for human review, never a new main label.
        status=('no_focus' if focus is None else 'new_candidate' if topic=='uncategorized'
                else 'aligned' if topic in CUES[focus][0] else 'alternative')
        for counter in (total,categories[topic]):
            counter['evaluated']+=1
            counter[status]+=1
            counter[cohort]+=1
            if focus is not None:
                counter['with_focus']+=1
                counter[cohort+'_with_focus']+=1
        if focus is not None:
            focuses[focus]['records']+=1
            focuses[focus][cohort]+=1
            focuses[focus][status]+=1
    fields=('evaluated','with_focus','aligned','new_candidate','alternative','no_focus',
            'grouped','ungrouped','grouped_with_focus','ungrouped_with_focus')
    def pack(c):
        return {k:c[k] for k in fields}
    def check(c):
        if not (c['evaluated']==c['with_focus']+c['no_focus']==
                c['grouped']+c['ungrouped'] and
                c['with_focus']==c['aligned']+c['new_candidate']+c['alternative']==
                c['grouped_with_focus']+c['ungrouped_with_focus']):
            raise ValueError('Inconsistent focus aggregate')
    check(total)
    old={x['id']:x for x in corpus['categories']}
    if total['evaluated']!=expected:
        raise ValueError('Full corpus focus denominator mismatch')
    for k,c in categories.items():
        check(c)
        if c['evaluated']!=old[k]['records'] or c['grouped']!=old[k]['grouped_records'] or c['ungrouped']!=old[k]['ungrouped_records']:
            raise ValueError('Focus category denominator mismatch')
    for k,c in focuses.items():
        if c['records']!=c['grouped']+c['ungrouped'] or c['records']!=c['aligned']+c['new_candidate']+c['alternative']:
            raise ValueError('Focus count mismatch')
    if sum(c['records'] for c in focuses.values())!=total['with_focus']:
        raise ValueError('Focus totals mismatch')
    base.update(status='complete',**pack(total),unique_texts_evaluated=len(focus_memo),
        categories=[{'id':k,**pack(categories[k])} for k in ids],
        focuses=[{'id':k,'label_hu':CUES[k][1],'label_en':CUES[k][2],
                  **{field:focuses[k][field] for field in ('records','grouped','ungrouped','aligned','new_candidate','alternative')}}
                 for k in sorted(CUES)])
    return base,focus_memo


def ai_semantic_profiles(store, algorithm, eligible, memo, focus_model=None, model_key=None, focus_memo=None):
    """Temporary aggregate-only profile for AI; do not change production labels."""
    from analysis.narrative_ai_context import semantic_profile, group_focus
    focus_memo={} if focus_memo is None else focus_memo
    scope = digest(['anchor-v1', algorithm])
    result = {}
    groups = store.db.execute('SELECT cluster_id FROM narrative_clusters WHERE scope=? ORDER BY cluster_id',(scope,)).fetchall()
    for (cid,) in groups:
        rows = store.db.execute('SELECT p.post_key,p.fingerprint FROM narrative_members m JOIN processed_posts p ON p.post_key=m.post_key WHERE m.scope=? AND m.cluster_id=?',(scope,cid)).fetchall()
        votes = []
        focus_votes = []
        for key,fp in rows:
            if eligible.get(key)!=fp:
                continue
            valid,topic,basis,_ = memo.get(fp,(False,None,None,None))
            if valid:
                votes.append((topic,basis))
                if focus_model is not None:
                    if fp not in focus_memo:
                        focus_memo[fp]=focus_model.decide(store.get_embedding(fp,model_key))
                    focus_votes.append(focus_memo[fp])
        result[cid] = semantic_profile(len(rows),votes)
        if focus_model is not None:
            result[cid].update(group_focus(len(rows),focus_votes))
    return result


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--store',type=Path,default=DEFAULT_DB)
    p.add_argument('--db',type=Path,default=ROOT/'database/migration_osint_monitor.db')
    p.add_argument('--algorithm-key',required=True)
    p.add_argument('--model-key',required=True)
    p.add_argument('--model-revision',required=True)
    p.add_argument('--clusters-log',type=Path,required=True)
    p.add_argument('--corpus-output',type=Path,required=True)
    p.add_argument('--ai-profile-output',type=Path)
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
        from analysis.narrative_clusters import build
        topic_model=TopicModel(examples)
        memo,summary=classify_corpus(s,texts,classify,lexical_key,eligible,expected,topic_model)
        clusters=build(s,a.algorithm_key)
        summary=add_group_coverage(s,a.algorithm_key,eligible,memo,summary)
        a.corpus_output.write_text(json.dumps(summary,ensure_ascii=False,allow_nan=False),encoding='utf-8')
        print('[INFO] Full corpus summary: '+json.dumps(summary,ensure_ascii=False),flush=True)
        a.clusters_log.write_text(json.dumps(clusters)+'\n',encoding='utf-8')
        if a.ai_profile_output:
            from analysis.narrative_ai_context import build_focus_model
            try:
                focus_model,focus_audit=build_focus_model(model,normalize)
            except Exception:
                focus_model=None
                focus_audit={'method':'focus_probe_synthetic_v1','passed':False,'error':True,'real_world_validated':False}
            try:
                with sqlite3.connect(a.db.resolve().as_uri()+'?mode=ro',uri=True) as db:
                    source_rows=db.execute('SELECT COUNT(*) FROM collected_posts').fetchone()[0]
                focus_summary,focus_memo=corpus_semantic_focus(s,a.algorithm_key,eligible,memo,expected,focus_model,summary,source_rows)
            except Exception:
                # A failed corpus extension must not disable the existing group probe.
                focus_memo={}
                focus_summary={'method':'corpus_semantic_focus_v1','status':'unavailable','error':True,
                    'eligible_source_keys':summary['source_eligible_keys'],
                    'compatible_vector_posts':summary['compatible_vector_posts'],
                    'classification_validated':False,'per_post_results_exported':False,'external_ai_text_requests':False}
            try:
                profiles=ai_semantic_profiles(s,a.algorithm_key,eligible,memo,focus_model,expected,focus_memo)
            except Exception:
                profiles=ai_semantic_profiles(s,a.algorithm_key,eligible,memo)
                print('[WARN] Group focus probe failed; general semantic profiles retained.',flush=True)
            focus_summary['focus_audit']=focus_audit
            summary['semantic_focus_summary']=focus_summary
            a.corpus_output.write_text(json.dumps(summary,ensure_ascii=False,allow_nan=False),encoding='utf-8')
            print('[INFO] Full corpus semantic focus: '+json.dumps(focus_summary,ensure_ascii=False),flush=True)
            print('[INFO] AI focus quality: '+json.dumps(focus_audit),flush=True)
            a.ai_profile_output.write_text(json.dumps({'profiles':profiles,'focus_audit':focus_audit},ensure_ascii=False),encoding='utf-8')
        print(json.dumps(label(s,a.algorithm_key,texts,classify,key,lexical_key=lexical_key,
            eligible=eligible,model_key=expected,topic_model=topic_model,corpus_memo=memo)),flush=True)
    finally:s.close()

if __name__=='__main__':main()











