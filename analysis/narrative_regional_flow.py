"""V18.5: regional/topic stratification of exact-text recurrence episodes."""
import argparse
import json
import os
import sqlite3
import tempfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from analysis.bot_coordination import normalize, as_utc
from analysis.narrative_platform_flow import stats, PLATFORMS
from analysis.intelligence_enrichment import IntelligenceEnrichment

ROOT = Path(__file__).resolve().parents[1]

def analyze(rows, classifier, start='2026-06-01', hours=72, now=None):
    now = now or datetime.now(timezone.utc)
    lower = as_utc(start)
    if lower is None or lower > now or hours <= 0:
        raise ValueError('Invalid period')
    groups = defaultdict(list); seen = set(); quality = Counter()
    for r in rows:
        quality['input_rows'] += 1
        t = as_utc(r['published_at']); p = str(r['source'] or '').strip().lower()
        key = (p, r['source_post_id']); n = normalize(r['text'])
        if not t or not lower <= t <= now or r['is_noise'] or p not in PLATFORMS or not key[1] or key in seen or len(n)<45:
            quality['excluded_rows'] += 1; continue
        seen.add(key); quality['eligible_posts'] += 1
        groups[n].append((t,p))
    if not seen: raise ValueError('No eligible posts')
    buckets = defaultdict(lambda: {'episodes':0,'posts':0,'repeat':[],'cross':[],'life':[],'origins':Counter(),'flows':defaultdict(list)})
    for n, items in groups.items():
        if len(items)<2: continue
        items.sort(); chunks=[]
        for item in items:
            if not chunks or (item[0]-chunks[-1][-1][0]).total_seconds()>hours*3600: chunks.append([])
            chunks[-1].append(item)
        classified = classifier.classify(n)
        labels = {k: sorted(set(classified.get(k,[]))) for k in ('regions','topics','countries')}
        labels['regions'] = labels['regions'] or (['GLOBAL'] if classified.get('global_context') else ['UNKNOWN'])
        labels['topics'] = labels['topics'] or ['uncategorized']
        labels['countries'] = labels['countries'] or ['UNKNOWN']
        for chunk in chunks:
            if len(chunk)<2: continue
            quality['repeated_episodes'] += 1
            first={}; t0=chunk[0][0]
            for t,p in chunk: first.setdefault(p,t)
            initial=sorted(p for p,t in first.items() if t==t0)
            lags=sorted((t-t0).total_seconds() for t in first.values())
            cross=lags[1] if len(lags)>1 else None
            keys=[('overall','all')]+[(kind,label) for kind,values in labels.items() for label in values]
            for kind,label in keys:
                b=buckets[kind,label]; b['episodes']+=1; b['posts']+=len(chunk)
                b['repeat'].append((chunk[1][0]-t0).total_seconds()); b['life'].append((chunk[-1][0]-t0).total_seconds())
                b['origins'][initial[0] if len(initial)==1 else 'simultaneous']+=1
                if cross is not None: b['cross'].append(cross)
                if len(initial)==1:
                    for p,t in first.items():
                        if p!=initial[0]: b['flows'][initial[0],p].append((t-t0).total_seconds())
    out=defaultdict(list)
    for (kind,label),b in sorted(buckets.items()):
        out[kind].append(dict(label=label,episodes=b['episodes'],posts=b['posts'],cross_platform_episodes=len(b['cross']),cross_platform_share=len(b['cross'])/b['episodes'],first_repeat=stats(b['repeat']),cross_platform=stats(b['cross']),lifespan=stats(b['life']),first_platform_counts=dict(b['origins']),platform_flows=[dict(earlier_platform=a,later_platform=c,**stats(v)) for (a,c),v in sorted(b['flows'].items())],small_sample=b['episodes']<5))
    return dict(schema_version='1.0',analysis_version='18.5',generated_at=now.isoformat(),start_date=start,episode_gap_hours=hours,match_type='exact_normalized_text',quality=dict(quality),classification=classifier.statistics(),breakdowns=dict(out),limitations=['Exact normalized text only; semantic groups not integrated.','Keyword labels describe text mentions, not verified locations or author locations.','Classification uses normalized text and enrichment rules only, not full regional pipeline.','Multi-label categories overlap; do not sum category counts.','Small samples below five episodes flagged, not suppressed.','Publication order is not proof of transmission; collection coverage incomplete.','No raw text, identifiers or URLs exported.'])

def main():
    p=argparse.ArgumentParser(); p.add_argument('--db',type=Path,default=ROOT/'database/migration_osint_monitor.db'); p.add_argument('--rules',type=Path,default=ROOT/'analysis/intelligence_rules.json'); p.add_argument('--output',type=Path,default=ROOT/'narrative-regional-flow.json'); p.add_argument('--start-date',default='2026-06-01'); p.add_argument('--hours',type=int,default=72); a=p.parse_args()
    classifier=IntelligenceEnrichment(json.loads(a.rules.read_text(encoding='utf-8')))
    with sqlite3.connect(a.db.resolve().as_uri()+'?mode=ro',uri=True) as db:
        db.row_factory=sqlite3.Row
        result=analyze(db.execute('SELECT source,source_post_id,text,published_at,is_noise FROM collected_posts'),classifier,a.start_date,a.hours)
    a.output.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(dir=a.output.parent)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f: json.dump(result,f,ensure_ascii=False,indent=2,allow_nan=False)
        os.replace(tmp,a.output)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
    print(result['quality'])

if __name__=='__main__': main()
