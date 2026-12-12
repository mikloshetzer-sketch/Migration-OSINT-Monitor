"""V18.6.4: observed candidate narrative timelines from cached groups."""
import argparse
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from analysis.narrative_store import NarrativeStore, digest, DEFAULT_DB


def timestamp(value):
    try:
        t = datetime.fromisoformat(value.replace('Z', '+00:00'))
        return t.astimezone(timezone.utc) if t.tzinfo else None
    except (ValueError, TypeError, AttributeError):
        return None


def profile(rows):
    posts = sorted(((t, p, l or 'unknown', timestamp(c)) for raw,p,l,c in rows if (t := timestamp(raw)) is not None), key=lambda x: x[:3])
    if len(posts) < 2:
        raise ValueError('Timeline requires two valid posts')
    first, last = posts[0][0], posts[-1][0]
    lag = lambda t: (t-first).total_seconds()
    platforms, languages = {}, {}
    hourly, daily = Counter(), Counter()
    platform_daily = defaultdict(Counter)
    delays, collected = [], []
    for t,p,l,c in posts:
        platforms.setdefault(p, lag(t))
        if l != 'unknown': languages.setdefault(l, lag(t))
        hourly[int(lag(t)//3600)] += 1
        day = t.date().isoformat()
        daily[day] += 1
        platform_daily[day][p] += 1
        if c is not None and c >= t:
            delays.append((c-t).total_seconds()); collected.append((c,p))
    first_platforms = sorted(p for p,v in platforms.items() if v == 0)
    first_languages = sorted(l for l,v in languages.items() if v == 0)
    cross = sorted(platforms.values())
    lang = sorted(languages.values())
    from statistics import median
    peak = max(hourly.values())
    collected.sort()
    return dict(posts=len(posts), first_published_at=first.isoformat(), last_published_at=last.isoformat(),
        first_platforms=first_platforms, first_languages=first_languages,
        first_repeat_seconds=lag(posts[1][0]), first_cross_platform_seconds=cross[1] if len(cross)>1 else None,
        first_cross_language_seconds=lang[1]-lang[0] if len(lang)>1 else None,
        first_known_language_offset_seconds=lang[0] if lang else None,
        observed_lifespan_seconds=lag(last), platform_first_lag_seconds=platforms,
        language_first_lag_seconds=languages, hourly_posts=dict(sorted(hourly.items())),
        daily_posts=dict(sorted(daily.items())), platform_daily_posts={d:dict(v) for d,v in sorted(platform_daily.items())},
        peak_hour_offsets=sorted(h for h,n in hourly.items() if n==peak), peak_hour_posts=peak,
        collection_time_valid_posts=len(delays), median_collection_delay_seconds=median(delays) if delays else None,
        first_collected_at=collected[0][0].isoformat() if collected else None,
        first_collected_platforms=sorted({p for c,p in collected if c==collected[0][0]}) if collected else [],
        collection_time_complete=len(delays)==len(posts))


def build(store, algorithm, rules_key):
    scope=digest(['anchor-v1',algorithm]); db=store.db
    if store.pending(algorithm): raise ValueError('Incomplete comparisons')
    groups=db.execute('SELECT cluster_id FROM narrative_clusters WHERE scope=? ORDER BY cluster_id',(scope,)).fetchall()
    db.execute('CREATE TABLE IF NOT EXISTS narrative_timelines (scope TEXT, cluster_id TEXT, rules_key TEXT, payload TEXT NOT NULL, PRIMARY KEY(scope,cluster_id,rules_key))')
    db.commit()
    result=[]
    with store.transaction():
        db.execute('DELETE FROM narrative_timelines WHERE scope=? AND rules_key=?',(scope,rules_key))
        for (cid,) in groups:
            label=db.execute('SELECT payload FROM narrative_labels WHERE scope=? AND cluster_id=? AND rules_key=?',(scope,cid,rules_key)).fetchone()
            if label is None: raise ValueError('Missing narrative label')
            rows=db.execute('SELECT p.published_at,p.platform,p.language,p.collected_at FROM narrative_members m JOIN processed_posts p ON p.post_key=m.post_key WHERE m.scope=? AND m.cluster_id=?',(scope,cid)).fetchall()
            data=profile(rows); data['label']=json.loads(label[0]); data['narrative_id']=cid
            db.execute('INSERT INTO narrative_timelines VALUES(?,?,?,?)',(scope,cid,rules_key,json.dumps(data,ensure_ascii=False)))
            result.append(data)
    return {'schema_version':'1.0','analysis_version':'18.6.4','generated_at':datetime.now(timezone.utc).isoformat(),'clusters':len(result),'cross_platform_clusters':sum(len(x['platform_first_lag_seconds'])>1 for x in result),'timelines':result,'limitations':['Observed publication order is not causal transmission or original source.','Stored language labels may be inaccurate.','Ties are simultaneous at recorded precision.','Recurrence beyond the matching window is not established.','Cluster IDs may change after historical additions.']}


def self_test():
    r=profile([('2026-06-01T00:00:00Z','x','en','2026-06-01T02:00:00Z'),('2026-06-01T00:15:00Z','reddit','es','2026-06-01T01:00:00Z')])
    assert r['first_cross_platform_seconds']==900 and r['first_cross_language_seconds']==900
    assert r['first_collected_platforms']==['reddit'] and r['first_platforms']==['x']
    assert r['median_collection_delay_seconds']==4950
    print('Timeline self-test PASS')


def main():
    p=argparse.ArgumentParser(); p.add_argument('--store',type=Path,default=DEFAULT_DB); p.add_argument('--algorithm-key'); p.add_argument('--rules-key'); p.add_argument('--output',type=Path,default=Path('narrative-timelines.json')); p.add_argument('--self-test',action='store_true'); a=p.parse_args()
    if a.self_test: self_test(); return
    if not a.algorithm_key or not a.rules_key: p.error('Both keys required')
    if a.output.resolve()==a.store.resolve(): p.error('Output must differ from store')
    s=NarrativeStore(a.store)
    try: result=build(s,a.algorithm_key,a.rules_key)
    finally: s.close()
    tmp=a.output.with_suffix(a.output.suffix+'.tmp'); tmp.write_text(json.dumps(result,ensure_ascii=False),encoding='utf-8'); tmp.replace(a.output)
    print(json.dumps({k:v for k,v in result.items() if k!='timelines'}))

if __name__=='__main__': main()
