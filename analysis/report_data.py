"""V17.2: read-only, section-oriented report inputs. No API calls."""
import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
REPO = 'https://github.com/mikloshetzer-sketch/Migration-OSINT-Monitor/blob/main/'
D, B, R, S = 'dashboard-data.json', 'bot-coordination.json', 'regional-intelligence.json', 'source-intelligence.json'
# Explicit aggregate fields only; raw posts, author identifiers and filter cells excluded.
FIELDS = {
 'operational': {D: 'kpis current_run operational_assessment regions region_activity'},
 'information': {D: 'kpis current_run sources source_activity information_activity_summary', S: 'total_posts category_summary daily_history'},
 'correlations': {D: 'correlation information_activity_weekly information_activity_summary operational_assessment'},
 'overview': {B: 'analysis_period parameters total_posts analyzed_posts excluded_posts distinct_authors coordination_signal_groups cross_platform_signals', R: 'quality start_date'},
 'platforms': {B: 'platform_counts analyzed_platform_counts signal_platform_counts temporal_activity', R: 'platform_quality'},
 'coordination': {B: 'coordination_signal_groups cross_platform_signals daily_signals similar_text_coordination recurring_coordination url_coordination'},
 'network': {B: 'extended_network priority_network'},
 'behavior': {B: 'behavior_analysis temporal_activity'},
 'topics': {B: 'narrative_analysis'},
 'historical': {B: 'historical_analysis analysis_period'},
 'quality': {B: 'excluded_posts limitations export_policy analysis_period', R: 'quality platform_quality classification_comparison enrichment_statistics limitations filter_cells_omitted_posts', D: 'technical_health collector_health technical_health_detail'},
 'languages': {R: 'language_counts platform_language daily_language influence_language quality'},
 'geography': {R: 'region_counts country_counts location_counts location_metadata region_metadata platform_region daily_region platform_country daily_country quality'},
 'regional_topics': {R: 'topic_counts region_topic platform_topic daily_topic language_topic influence_topic influence_region influence_country topic_metadata quality'},
}
# Restrict free-text or potentially identifying nested fields from aggregate exports.
BLOCK = {'author','authors','author_id','author_ids','related_authors','text','excerpt','representative_text','url','urls','source_url','post_id','post_ids','source_post_id','text_hash','text_hashes','error_message','summary','strongest_match','top_domains','top_patterns','top_pair_patterns','run_uuid','id','warning','historical_review_warning'}

def clean(value):
    if isinstance(value, dict):
        return {k: clean(v) for k,v in value.items() if k.lower() not in BLOCK}
    if isinstance(value, list):
        return [clean(v) for v in value]
    return value

def load_report_data(root=ROOT, now=None):
    root = Path(root)
    now = now or datetime.now(timezone.utc)
    rules = json.loads((root/'config/ai_report_rules.json').read_text(encoding='utf-8'))
    expected = [s['id'] for s in rules['sections']]
    if expected != list(FIELDS):
        raise ValueError('Report rules and section mapping disagree')
    datasets, sources, warnings = {}, [], []
    for name in rules['inputs']['required'] + rules['inputs']['optional']:
        required = name in rules['inputs']['required']
        try:
            raw = (root/name).read_bytes()
            data = json.loads(raw)
            stamp = data.get('updated_at') or data.get('generated_at')
            dt = datetime.fromisoformat(stamp.replace('Z','+00:00'))
            if dt.tzinfo is None:
                raise ValueError('Missing timezone')
            age = (now-dt).total_seconds()/3600
            if not -1 <= age <= rules['inputs']['max_age_hours']:
                raise ValueError(f'Input age {age:.2f} hours outside allowed range')
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            if required:
                raise ValueError(f'{name}: {exc}') from exc
            warnings.append(f'{name}: optional input unavailable or stale')
            continue
        datasets[name] = data
        sources.append({'id':f'D{len(sources)+1}', 'dataset':name,'url':REPO+name,'snapshot_timestamp':stamp,'sha256':hashlib.sha256(raw).hexdigest(),'age_hours':round(age,2)})
    sections = []
    for spec in rules['sections']:
        metrics, missing = {}, []
        for name, keys in FIELDS[spec['id']].items():
            if name not in datasets:
                missing.append(name)
                continue
            data = datasets[name]
            metrics[name] = {k:clean(data[k]) for k in keys.split() if k in data}
            missing.extend(f'{name}:{k}' for k in keys.split() if k not in data)
        if not any(metrics.values()):
            raise ValueError(f'No metrics for {spec["id"]}')
        sections.append({'spec':spec,'metrics':metrics,'missing_fields':missing,'source_ids':[s['id'] for s in sources if s['dataset'] in metrics]})
    # Public source links only, without raw post content or personal identifiers.
    links, seen = [], set()
    for key in ('live_events','early_warning_signals','influence_signals','influence_narratives','crossing_access_signals'):
        for row in datasets[D].get(key, []):
            url = row.get('source_url') or row.get('url')
            if not isinstance(url,str) or len(url)>1800 or url in seen:
                continue
            try:
                p = urlsplit(url)
                if p.scheme != 'https' or not p.hostname or p.username or p.password:
                    continue
            except ValueError:
                continue
            seen.add(url)
            links.append({'id':f'S{len(links)+1}','url':url,'platform':row.get('source'),'published_at':row.get('published_at'),'collected_at':row.get('collected_at') or row.get('first_detected_at'),'dataset':D,'metric_path':key,'verification':'unverified source link'})
    return {'schema_version':'17.2','generated_at':now.isoformat(),'rules_version':rules['rules_version'],'sources':sources,'source_links':links,'sections':sections,'warnings':warnings,'limitations':['Input snapshots may have different reference periods and denominators.','Source links are not independently verified; no raw source claims are supplied.','Missing fields are not zero.']}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--root',type=Path,default=ROOT)
    parser.add_argument('--output',type=Path)
    args=parser.parse_args()
    data=load_report_data(args.root)
    if args.output:
        args.output.write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    print(json.dumps({'sections':len(data['sections']),'sources':data['sources'],'warnings':data['warnings'],'missing_fields':{s['spec']['id']:s['missing_fields'] for s in data['sections']}},ensure_ascii=False,indent=2))

if __name__=='__main__':
    main()
