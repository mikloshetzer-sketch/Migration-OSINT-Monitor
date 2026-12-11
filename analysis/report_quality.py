"""V17.4: deterministic staged-report gate; no API calls or publication."""
import hashlib
import json
import re
from pathlib import Path
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
CITE = re.compile(r'\[([DS]\d+)\]')
NUMBER = re.compile(r'(?<![\w])[-+]?\d+(?:[ \u00a0\u202f]\d{3})*(?:[,.]\d+)?(?!\w)')
SUMMARY = ('introduction','executive_summary','overall_conclusions','limitations','english_summary')

def numeric_values(value):
    if isinstance(value, bool): return set()
    if isinstance(value, (int,float)): return {Decimal(str(value))}
    if isinstance(value, dict):
        return set().union(*(numeric_values(v) for v in value.values()))
    if isinstance(value,list):
        return set().union(*(numeric_values(v) for v in value))
    return set()

def numeric_candidates(body, metrics):
    # Diagnostic only: dates, derived ratios and rounding require semantic review.
    values = numeric_values(metrics)
    body = CITE.sub('',body)
    body = re.sub(r'\b\d{4}[-.]\s*\d{1,2}[-.]\s*\d{1,2}\.?', '', body)
    unknown = []
    for match in NUMBER.finditer(body):
        raw = match.group()
        n = Decimal(re.sub(r'\s','',raw).replace(',','.'))
        if n not in values and raw not in unknown: unknown.append(raw)
    return unknown

def validate(report, rules, root=ROOT):
    root=Path(root); errors=[]; warnings=[]
    def require(condition, message):
        if not condition: errors.append(message)
    cover=rules['cover']; path=root/cover['path']
    require(path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest()==cover['sha256'], 'Cover missing or hash mismatch')
    require(report.get('schema_version')=='17.3','Unexpected report schema')
    require(report.get('quality_review',{}).get('automated_pass') is True,'AI audit not passed')
    data=report['report_data']; specs=rules['sections']; sections=report['sections']
    require(data['rules_version']==rules['rules_version'],'Rules version mismatch')
    require(len(specs)==len(sections)==14,'Expected 14 sections')
    require([s['id'] for s in sections]==[s['id'] for s in specs],'Section order mismatch')
    require([s['spec'] for s in data['sections']]==specs,'Input section specification mismatch')
    sources={s['id']:s for s in data['sources']}
    require(len(sources)==len(data['sources']),'Duplicate source IDs')
    require(set(rules['inputs']['required']) <= {s['dataset'] for s in sources.values()},'Required dataset missing')
    generated=datetime.fromisoformat(report['generated_at'])
    require(report['date']==generated.astimezone(ZoneInfo(rules['timezone'])).date().isoformat(),'Report date mismatch')
    for s in sources.values():
        p=root/s['dataset']; require(p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest()==s['sha256'],f"Snapshot changed: {s['dataset']}")
        age=(generated-datetime.fromisoformat(s['snapshot_timestamp'].replace('Z','+00:00'))).total_seconds()/3600
        require(-1<=age<=rules['inputs']['max_age_hours'],f"Stale snapshot: {s['dataset']}")
    used=set()
    for section,spec,inputs in zip(sections,specs,data['sections']):
        sid=spec['id']; body=section['body']; refs=set(CITE.findall(body)); used.update(refs)
        require(all(section.get(k)==spec[k] for k in ('id','number','title','dashboard')),f'{sid}: metadata mismatch')
        count=section['sentence_count']
        require(type(count) is int and spec['min_sentences']<=count<=spec['max_sentences'],f'{sid}: sentence count metadata invalid')
        require(bool(body.strip()) and bool(refs) and refs<=set(inputs['source_ids']) and refs==set(section['source_ids']),f'{sid}: invalid references')
        require(bool(NUMBER.search(CITE.sub('',body))),f'{sid}: no numeric data')
        if len(re.findall(r'[.!?](?=\s|$)',body))<count: errors.append(f'{sid}: fewer sentence endings than declared')
        candidates=numeric_candidates(body,inputs['metrics'])
        if candidates: warnings.append({'section':sid,'numbers_requiring_semantic_review':candidates})
    for key in SUMMARY:
        body=report.get(key,''); require(isinstance(body,str) and bool(body.strip()),f'Missing {key}')
        refs=set(CITE.findall(body)); used.update(refs); require(refs<=sources.keys(),f'{key}: unknown citation')
    published={s['id']:s for s in report['sources']}
    require(set(published)==used and all(sources.get(k)==v for k,v in published.items()),'Bibliography mismatch')
    return {'version':'17.4','passed':not errors,'errors':errors,'numeric_diagnostics':warnings,'scope':'Structural, snapshot and reference checks. Numeric diagnostics are not proof of factual accuracy. PDF checks pending.'}

def main():
    rules=json.loads((ROOT/'config/ai_report_rules.json').read_text(encoding='utf-8'))
    report=json.loads((ROOT/'ai-report-staged.json').read_text(encoding='utf-8'))
    result=validate(report,rules)
    print(json.dumps(result,ensure_ascii=False,indent=2))
    if not result['passed']: raise SystemExit(1)

if __name__=='__main__': main()
