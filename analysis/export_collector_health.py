"""Export aggregate Collector Health telemetry; no raw posts or identities."""
import json
import sys
from pathlib import Path
from datetime import datetime, timedelta, timezone

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from database.database import get_session, engine
from database.models import CollectorHealthRun, CollectorQueryStat
from sqlalchemy import inspect

PLATFORMS = ('X', 'REDDIT', 'MASTODON', 'TELEGRAM')
OUTPUT = ROOT / 'collector-health.json'
FIELDS = ('queries_attempted','queries_succeeded','queries_empty','queries_failed','queries_skipped','posts_returned','unique_posts','newly_seen_posts','noise_posts','missing_language_posts','missing_timestamp_posts','request_count','http_errors','rate_limit_errors','collector_errors','cache_hits','duration_seconds')

def decode(value):
    try:
        return json.loads(value) if value else None
    except (ValueError, TypeError):
        return None

def serialize(row):
    result = {}
    for col in row.__table__.columns:
        if col.name == 'id':
            continue
        value = getattr(row, col.name)
        if isinstance(value, datetime):
            value = value.replace(tzinfo=timezone.utc).isoformat() if value.tzinfo is None else value.astimezone(timezone.utc).isoformat()
        if col.name.endswith('_json'):
            result[col.name[:-5]] = decode(value)
        else:
            result[col.name] = value
    returned, unique = result.get('posts_returned'), result.get('unique_posts', result.get('unique_within_query'))
    result['duplicate_posts'] = returned - unique if returned is not None and unique is not None and returned >= unique else None
    result['duplicate_rate_pct'] = round(100 * result['duplicate_posts'] / returned, 2) if returned and result['duplicate_posts'] is not None else None
    return result

def summarize(rows):
    out = {'platform_records': len(rows), 'runs': len({r['run_id'] for r in rows})}
    for key in FIELDS + ('duplicate_posts',):
        values = [r.get(key) for r in rows if r.get('status') != 'SKIPPED']
        measured = [v for v in values if v is not None]
        out[key] = sum(measured) if measured and len(measured) == len(values) else None
    out['duplicate_rate_pct'] = round(100*out['duplicate_posts']/out['posts_returned'],2) if out['posts_returned'] and out['duplicate_posts'] is not None else None
    return out

def export():
    now = datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=30)).replace(tzinfo=None)
    payload = {'schema_version':'1.0','generated_at':now.isoformat(),'status':'NO_DATA','latest_run':None,'history':[], 'windows':{}, 'notes':{'time_zone':'UTC','history_window_days':30,'unique_posts':'Unique within each platform and run; sums across runs are not globally unique.','null':'Not measured or incomplete coverage.','duration_seconds':'Sum of query durations, not workflow wall time.'}}
    tables = set(inspect(engine).get_table_names())
    if {'collector_health_runs','collector_query_stats'} <= tables:
        with get_session() as session:
            latest = session.query(CollectorHealthRun.run_id).order_by(CollectorHealthRun.run_id.desc()).first()
            if latest:
                rid = latest[0]
                latest_rows = [serialize(r) for r in session.query(CollectorHealthRun).filter_by(run_id=rid).order_by(CollectorHealthRun.platform).all()]
                queries = [serialize(r) for r in session.query(CollectorQueryStat).filter_by(run_id=rid).order_by(CollectorQueryStat.platform,CollectorQueryStat.query_id).all()]
                history = [serialize(r) for r in session.query(CollectorHealthRun).filter(CollectorHealthRun.completed_at >= cutoff).order_by(CollectorHealthRun.run_id,CollectorHealthRun.platform).all()]
                payload.update(status='OK',latest_run={'run_id':rid,'platforms':latest_rows,'queries':queries,'totals':summarize(latest_rows)},history=history)
    for days in (7,30):
        start = now - timedelta(days=days)
        rows = [r for r in payload['history'] if r['completed_at'] and datetime.fromisoformat(r['completed_at']) >= start]
        payload['windows'][str(days)] = {'totals':summarize(rows),'platforms':{p:summarize([r for r in rows if r['platform']==p]) for p in PLATFORMS}}
    temp = OUTPUT.with_suffix('.json.tmp')
    temp.write_text(json.dumps(payload,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    temp.replace(OUTPUT)
    print(f'COLLECTOR HEALTH EXPORT | status={payload["status"]} | history={len(payload["history"])} | file={OUTPUT.name}')

if __name__ == '__main__':
    export()
