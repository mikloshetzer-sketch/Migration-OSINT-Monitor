"""Read-only aggregate language and regional intelligence, V13."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone, date
import html
import json
from pathlib import Path
import re
import sqlite3
import unicodedata

ROOT = Path(__file__).resolve().parent
URL = re.compile(r'https?://\S+|www\.\S+', re.I)

def normalize(value):
    value = URL.sub(' ', html.unescape(value or ''))
    value = unicodedata.normalize('NFKC', value).casefold()
    return ' '.join(re.sub(r'[^\w\u0300-\u036f]+', ' ', value).split())

def patterns(words):
    words = sorted({normalize(w) for w in words} - {''}, key=len, reverse=True)
    return re.compile(r'(?<!\w)(?:' + '|'.join(map(re.escape, words)) + r')(?!\w)') if words else re.compile(r'(?!)')

def timestamp(value):
    try:
        dt = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    except (ValueError, TypeError):
        return None

def language_code(value, unknown):
    value = str(value or '').strip().lower().replace('_', '-').split('-')[0]
    return value if value not in unknown and re.fullmatch(r'[a-z]{2,3}', value) else 'unknown'

def analyze(db, rules, model, start, now=None):
    now = now or datetime.now(timezone.utc)
    config = rules['language_detection']
    unknown = set(config['unknown_codes'])
    regions = {k: patterns(v['keywords']) for k,v in rules['regions'].items()}
    topics = {k: patterns(v['keywords']) for k,v in rules['topics'].items()}
    global_pattern = patterns(rules['global_context_keywords'])
    counts = defaultdict(Counter)
    cubes = Counter()
    quality = Counter()
    platform_quality = defaultdict(Counter)
    conn = sqlite3.connect(Path(db).resolve().as_uri()+'?mode=ro', uri=True)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute('PRAGMA query_only=ON')
        for row in conn.execute('SELECT source, text, language, published_at, is_noise, influence_detected FROM collected_posts'):
            quality['database_posts'] += 1
            dt = timestamp(row['published_at'])
            if dt is None or dt > now:
                quality['invalid_or_future_date'] += 1; continue
            if dt.date() < start:
                quality['before_start'] += 1; continue
            if row['is_noise']:
                quality['excluded_noise'] += 1; continue
            text = normalize(row['text'])
            if not text:
                quality['empty_text'] += 1; continue
            platform = str(row['source']).lower()
            if platform not in {'x','reddit','telegram','mastodon'}: platform = 'other'
            day = dt.date().isoformat()
            q = platform_quality[platform]
            quality['analyzed_posts'] += 1; q['posts'] += 1
            stored = language_code(row['language'], unknown)
            detected = 'unknown'
            if sum(c.isalpha() for c in text) >= config['minimum_characters']:
                labels, scores = model.predict(text, k=1)
                if len(labels) and float(scores[0]) >= config['minimum_confidence']:
                    detected = language_code(labels[0].removeprefix('__label__'), unknown)
            lang = stored if stored != 'unknown' else detected
            origin = 'stored' if stored != 'unknown' else ('detected' if detected != 'unknown' else 'unknown')
            q[origin] += 1
            if stored != 'unknown' and detected != 'unknown':
                q['comparable_languages'] += 1
                q['language_disagreements'] += int(stored != detected)
            rr = sorted(k for k,p in regions.items() if p.search(text))
            tt = sorted(k for k,p in topics.items() if p.search(text))
            if rr: q['region_matched'] += 1
            if tt: q['topic_matched'] += 1
            rr = rr or (['GLOBAL'] if global_pattern.search(text) else ['UNKNOWN'])
            tt = tt or ['uncategorized']
            counts['language_counts'][lang] += 1
            for key, value in [('platform_language',platform),('daily_language',day)]:
                counts[key][(value,lang)] += 1
            for r in rr:
                counts['region_counts'][r] += 1
                counts['platform_region'][(platform,r)] += 1
                counts['daily_region'][(day,r)] += 1
                counts['language_region'][(lang,r)] += 1
                for t in tt: counts['region_topic'][(r,t)] += 1
            for t in tt:
                counts['topic_counts'][t] += 1
                counts['language_topic'][(lang,t)] += 1
            # Exact category sets preserve unique-post denominators for combined filters.
            cubes[(day,platform,lang,tuple(rr),tuple(tt),bool(row['influence_detected']))] += 1
    finally:
        conn.close()
    def matrix(counter):
        out = defaultdict(dict)
        for (a,b),n in sorted(counter.items()): out[a][b] = n
        return dict(out)
    result = {k: dict(counts[k]) for k in ['language_counts','region_counts','topic_counts']}
    for k in ['platform_language','daily_language','platform_region','daily_region','language_region','region_topic','language_topic']:
        result[k] = matrix(counts[k])
    # Sparse combinations remain aggregate; omit small cells from public export.
    result['filter_cells'] = [{'date':d,'platform':p,'language':l,'regions':list(r),'topics':list(t),'influence_flag':f,'count':n} for (d,p,l,r,t,f),n in sorted(cubes.items()) if n >= 5]
    result['filter_cells_omitted_posts'] = sum(n for n in cubes.values() if n < 5)
    result.update({'analysis_version':'13.2','rules_version':rules['rules_version'],'start_date':start.isoformat(),'generated_at':now.isoformat(),'quality':dict(quality),'platform_quality':{k:dict(v) for k,v in platform_quality.items()},'region_metadata':{k:{a:v[a] for a in ('label_hu','label_en','parent','latitude','longitude')} for k,v in rules['regions'].items()},'topic_metadata':{k:{a:v[a] for a in ('label_hu','label_en')} for k,v in rules['topics'].items()},'limitations':['Keyword mentions are not verified routes, events or endorsements.','Multiple regions and topics per post; totals can exceed post count.','Stored language takes precedence; model disagreements are reported.','Influence flag is an existing classifier flag, not bot coordination.','Filter cells below five posts are omitted; filtered totals are incomplete.','Region coordinates are illustrative anchors, not event locations.','Collected posts are not a representative sample of social media.']})
    assert sum(result['language_counts'].values()) == quality['analyzed_posts']
    assert sum(quality[k] for k in ('analyzed_posts','before_start','invalid_or_future_date','excluded_noise','empty_text')) == quality['database_posts']
    return result

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--db', default='database/migration_osint_monitor.db')
    parser.add_argument('--rules', default=str(ROOT/'intelligence_rules.json'))
    parser.add_argument('--model', required=True)
    parser.add_argument('--start-date')
    parser.add_argument('--output', default='regional-intelligence.json')
    args = parser.parse_args()
    rules = json.loads(Path(args.rules).read_text(encoding='utf-8'))
    import fasttext
    model = fasttext.load_model(args.model)
    result = analyze(args.db,rules,model,date.fromisoformat(args.start_date or rules['analysis_start_date']))
    target = Path(args.output)
    temp = target.with_suffix(target.suffix+'.tmp')
    temp.write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    temp.replace(target)
    print(json.dumps(result['quality'],ensure_ascii=False))

if __name__ == '__main__':
    main()
