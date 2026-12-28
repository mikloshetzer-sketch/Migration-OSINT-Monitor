"""Read-only aggregate coverage audit of the existing narrative cache.
No content, IDs, fingerprints, model blobs, membership lists or record-level output.
The operational and noise rows are counted, but not fingerprinted by this audit.
"""
from __future__ import annotations
import argparse, json, math, re, sqlite3, struct
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from analysis.bot_coordination import normalize, as_utc
from analysis.narrative_store import digest

PLATFORMS=('x','reddit','mastodon','telegram','facebook','other')
START='2026-06-01'
MODEL='sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2'
# Exact versions already pinned by narrative-incremental.yml and case-intelligence.yml.
VERSIONS=('5.7.0','5.27.1','2.15.0+cpu')
UNKNOWN={'','unknown','und','qme','unk','none','null','nan'}


def opendb(p):
    c=sqlite3.connect(Path(p).resolve().as_uri()+'?mode=ro',uri=True)
    c.execute('PRAGMA query_only=ON')
    c.row_factory=sqlite3.Row
    return c


def platform(v):
    p=str(v or '').strip().lower()
    return p if p in PLATFORMS[:-1] else 'other'


def known_lang(v):
    s=str(v or '').strip().lower()
    return s not in UNKNOWN and bool(re.fullmatch(r'[a-z]{2,3}(?:[-_][a-z]{2,4})?',s))


def state_read(path):
    meta={'state_available':Path(path).is_file(),'expected_model_available':False,'matching_scope_available':False,'classification_cache_available':False,'model_key_count':None}
    data={'processed':{},'vectors':set(),'invalid':set(),'comparison':set(),'members':set(),'classified':set()}
    if not meta['state_available']:return meta,data
    pin=Path(path).parent/'model-revision.txt'
    revision=pin.read_text().strip() if pin.is_file() else ''
    key=digest([MODEL,revision,'normalize-v18.2','unit-float32',*VERSIONS]) if re.fullmatch('[a-f0-9]{40}',revision) else None
    algo=digest(['exact-semantic-v1',key,72,.85]) if key else None
    scope=digest(['anchor-v1',algo]) if algo else None
    with closing(opendb(path)) as c:
        tables={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if 'processed_posts' in tables:
            data['processed']={r['post_key']:(r['fingerprint'],r['published_at'],r['language']) for r in c.execute('SELECT post_key,fingerprint,published_at,language FROM processed_posts')}
        meta['processed_table_present']='processed_posts' in tables
        if 'semantic_embeddings' in tables:
            meta['model_key_count']=c.execute('SELECT COUNT(DISTINCT model_key) FROM semantic_embeddings').fetchone()[0]
            if key:
                for r in c.execute('SELECT fingerprint,dimensions,vector FROM semantic_embeddings WHERE model_key=?',(key,)):
                    meta['expected_model_available']=True
                    dim=r['dimensions']; blob=r['vector']
                    if type(dim) is not int or dim<1 or dim>4096 or not isinstance(blob,bytes) or len(blob)!=4*dim:
                        data['invalid'].add(r['fingerprint']);continue
                    vals=struct.iter_unpack('<f',blob)
                    valid=True; nonzero=False
                    for (v,) in vals:
                        if not math.isfinite(v):valid=False;break
                        nonzero=nonzero or v!=0.0
                    (data['vectors'] if valid and nonzero else data['invalid']).add(r['fingerprint'])
        if algo and 'comparison_state' in tables:
            data['comparison']={r[0] for r in c.execute('SELECT post_key FROM comparison_state WHERE algorithm_key=?',(algo,))}
        if scope and 'narrative_members' in tables:
            data['members']={r[0] for r in c.execute('SELECT post_key FROM narrative_members WHERE scope=?',(scope,))}
            meta['matching_scope_available']=bool(data['members'])
        if 'classification_cache' in tables:
            meta['classification_cache_available']=True
            # Existing cache under ANY rule key; no claim of current-rule validity.
            data['classified']={r[0] for r in c.execute('SELECT DISTINCT fingerprint FROM classification_cache')}
    return meta,data


def audit(source,state,now=None):
    now=now or datetime.now(timezone.utc); lower=as_utc(START)
    if Path(source).resolve()==Path(state).resolve():raise ValueError('database paths must differ')
    meta,cache=state_read(state)
    totals=defaultdict(Counter); seen=set(); eligible_fps=set(); missing_fps=set(); total=0
    with closing(opendb(source)) as c:
        cols={r[1] for r in c.execute('PRAGMA table_info(collected_posts)')}
        if not {'source','source_post_id','published_at','language','is_noise','is_operational','text'}<=cols:raise ValueError('source schema')
        rows=c.execute('''SELECT source,source_post_id,published_at,language,is_noise,is_operational,
                         CASE WHEN is_noise=0 AND is_operational=0 THEN text ELSE NULL END AS eligible_text
                         FROM collected_posts''')
        for r in rows:
            total+=1; p=platform(r['source']); b=totals[p];b['records']+=1
            b['language_known' if known_lang(r['language']) else 'language_unknown']+=1
            if r['is_noise']!=0:b['excluded_noise_or_unknown']+=1;continue
            if r['is_operational']!=0:b['excluded_operational_or_unknown']+=1;continue
            if p=='other' or not r['source_post_id']:b['excluded_identity_or_platform']+=1;continue
            t=as_utc(r['published_at'])
            if t is None or t>now:b['excluded_invalid_or_future_time']+=1;continue
            if t<lower:b['excluded_before_start']+=1;continue
            normalized=normalize(r['eligible_text'])
            if len(normalized)<45:b['excluded_short_normalized_text']+=1;continue
            k=digest([p,str(r['source_post_id'])]); f=digest(normalized)
            if k in seen:b['excluded_duplicate_key']+=1;continue
            seen.add(k);eligible_fps.add(f);b['eligible']+=1
            old=cache['processed'].get(k)
            if old is None:b['missing_processed']+=1
            elif old[0]!=f:b['stale_fingerprint']+=1
            elif as_utc(old[1])!=t or str(old[2] or 'unknown').lower()!=str(r['language'] or 'unknown').strip().lower():b['changed_time_or_language']+=1
            else:b['current_processed']+=1
            if f in cache['vectors']:b['compatible_valid_vector']+=1
            else:
                missing_fps.add(f)
                b['invalid_vector' if f in cache['invalid'] else 'missing_compatible_vector']+=1
            fresh=old is not None and old[0]==f and as_utc(old[1])==t
            if fresh and k in cache['comparison'] and f in cache['vectors']:
                b['comparison_complete']+=1
                b['current_group_member' if k in cache['members'] else 'comparison_complete_ungrouped']+=1
            if f in cache['classified']:b['any_rule_classification_cached']+=1
    fields=('records','language_known','language_unknown','excluded_noise_or_unknown','excluded_operational_or_unknown','excluded_identity_or_platform','excluded_invalid_or_future_time','excluded_before_start','excluded_short_normalized_text','excluded_duplicate_key','eligible','missing_processed','stale_fingerprint','changed_time_or_language','current_processed','compatible_valid_vector','invalid_vector','missing_compatible_vector','comparison_complete','current_group_member','comparison_complete_ungrouped','any_rule_classification_cached')
    rows=[{'platform':p,**{k:totals[p][k] for k in fields}} for p in PLATFORMS]
    summary={k:sum(r[k] for r in rows) for k in fields}
    return {'schema_version':1,'method':'existing_narrative_coverage_audit_v1','generated_at':now.isoformat(),'source_records':total,'start_date_utc':START,'min_normalized_chars':45,'model_compatibility_expected_versions':{'sentence_transformers':VERSIONS[0],'transformers':VERSIONS[1],'torch':VERSIONS[2]},'state':meta,'totals':summary,'platforms':rows,'eligible_unique_texts':len(eligible_fps),'unique_texts_missing_compatible_valid_vectors':len(missing_fps),'new_collection':False,'database_writes':False,'limitations':['Non-noise and non-operational scope for fingerprints; all source records counted. The existing general narrative engine may have a broader scope.','Model key checked against pinned workflow versions; structural vector validity is not semantic quality.','Classification cached under any rule version; current rule compatibility not asserted.','Comparison completed without a group is not a failure. No group IDs or individual matches exported.','If the state is missing, incompatible or has no matching scope, apparent missing coverage is not proof of absent historical analysis.']}


def main():
    p=argparse.ArgumentParser();p.add_argument('--db',type=Path,default=Path('database/migration_osint_monitor.db'));p.add_argument('--state',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    result=audit(a.db,a.state);a.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n');print(json.dumps(result,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
