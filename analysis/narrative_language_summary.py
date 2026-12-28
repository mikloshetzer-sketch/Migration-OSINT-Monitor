"""Aggregate inferred text languages for already existing narrative groups.

Read-only source and analysis state; estimates are never stored per post.
Existing stored-language counts and original timelines remain untouched.
"""
import argparse,json,math,sqlite3
from collections import Counter,defaultdict
from contextlib import closing
from pathlib import Path
from analysis.narrative_language_quality import clean,language,THRESHOLD,LANGS
from analysis.bot_coordination import normalize
from analysis.narrative_store import digest

MIN_GROUP=10
MIN_CELL=5

def dbread(path):
    c=sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True)
    c.execute('PRAGMA query_only=ON')
    return c

def visible(counts):
    return {k:v for k,v in sorted(counts.items()) if v>=MIN_CELL}

def annotate(source,state,algorithm,report,detector):
    if report.get('schema_version')!='1.0' or not isinstance(report.get('timelines'),list):raise ValueError('timeline schema')
    rows=report['timelines']
    lookup={r['narrative_id']:r for r in rows}
    if len(lookup)!=len(rows):raise ValueError('duplicate groups')
    scope=digest(['anchor-v1',algorithm])
    members={}; group_sizes=Counter(); group_unknown=Counter()
    with closing(dbread(state)) as db:
        for cid,key,fp,p,lang in db.execute('SELECT m.cluster_id,m.post_key,p.fingerprint,p.platform,p.language FROM narrative_members m JOIN processed_posts p ON p.post_key=m.post_key WHERE m.scope=?',(scope,)):
            if cid not in lookup:raise ValueError('state/export mismatch')
            group_sizes[cid]+=1
            if language(lang) is None:
                members[key]=(cid,fp,str(p or '').strip().lower())
                group_unknown[cid]+=1
    if set(group_sizes)!=set(lookup) or any(group_sizes[k]!=r['posts'] for k,r in lookup.items()):raise ValueError('group size mismatch')
    total=Counter();per_group=defaultdict(Counter)
    cache={};seen=set();eligible=accepted=errors=0
    with closing(dbread(source)) as db:
        cols={r[1] for r in db.execute('PRAGMA table_info(collected_posts)')}
        if not {'source','source_post_id','text','language','is_noise','is_operational'}<=cols:raise ValueError('source schema')
        for p,sid,text,raw in db.execute('SELECT source,source_post_id,text,language FROM collected_posts WHERE is_noise=0 AND is_operational=0'):
            if not sid or language(raw) is not None:continue
            p=str(p or '').strip().lower();key=digest([p,str(sid)])
            item=members.get(key)
            if item is None or key in seen:continue
            cid,fp,platform=item
            if p!=platform or not isinstance(text,str) or digest(normalize(text))!=fp:continue
            seen.add(key)
            stripped=clean(text)
            if not stripped:continue
            eligible+=1
            ck=digest(stripped)
            if ck not in cache:
                try:
                    code,score=detector(stripped);code=language(code)
                    if code and math.isfinite(score) and THRESHOLD<=score<=1:
                        cache[ck]=code if code in LANGS else 'other'
                    else:cache[ck]=None
                except Exception:
                    cache[ck]=None;errors+=1
            value=cache[ck]
            if value is not None:
                accepted+=1;total[value]+=1;per_group[cid][value]+=1
    # Group-level estimates only for sufficiently large existing groups,
    # no timing/platform cross-tabs, no item keys, no new individual attributes.
    displayed=0
    for cid,r in lookup.items():
        r.pop('language_estimate',None)
        counts=visible(per_group[cid])
        if r['posts']>=MIN_GROUP and counts:
            r['language_estimate']={'counts':counts,'visible_count':sum(counts.values()),'method':'langdetect_aggregate_v1'}
            displayed+=1
    report['language_estimate_summary']={
        'method':'langdetect_aggregate_v1','minimum_group_size':MIN_GROUP,'minimum_cell':MIN_CELL,
        'score_threshold':THRESHOLD,'grouped_records':sum(group_sizes.values()),
        'unknown_stored_language_records':len(members),'eligible_unknown_records':eligible,
        'accepted_estimates':accepted,'unique_detector_errors':errors,
        'counts':visible(total),'groups_with_displayable_estimates':displayed,
        'original_labels_unchanged':True,
        'limitations':['Only already grouped non-noise, non-operational records with unchanged text and missing stored language.',
            'No per-post language estimates are exported or written to either database.',
            'Counts below five are not displayed; missing values are not zero.',
            'The detector score is not calibrated confidence; language estimates are not verified labels.',
            'Publication times and platform-flow metrics still use original stored fields.']
    }
    return report

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--source',type=Path,default=Path('database/migration_osint_monitor.db'))
    p.add_argument('--state',type=Path,required=True)
    p.add_argument('--algorithm-key',required=True)
    p.add_argument('--timeline',type=Path,required=True)
    a=p.parse_args()
    if a.timeline.resolve() in (a.source.resolve(),a.state.resolve()):p.error('invalid output')
    from langdetect import detect_langs,DetectorFactory
    DetectorFactory.seed=0
    def detector(s):
        values=detect_langs(s)
        return (values[0].lang,float(values[0].prob)) if values else (None,0.)
    d=json.loads(a.timeline.read_text(encoding='utf-8'))
    d=annotate(a.source,a.state,a.algorithm_key,d,detector)
    tmp=a.timeline.with_suffix('.language.tmp')
    tmp.write_text(json.dumps(d,ensure_ascii=False,allow_nan=False),encoding='utf-8');tmp.replace(a.timeline)
    print(json.dumps(d['language_estimate_summary'],ensure_ascii=False))
if __name__=='__main__':main()
