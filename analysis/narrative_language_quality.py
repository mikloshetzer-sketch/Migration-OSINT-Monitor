"""One-time, local aggregate language-quality audit; never writes the source DB."""
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
import argparse, hashlib, heapq, json, re, sqlite3, unicodedata

PLATFORMS=('x','reddit','mastodon','telegram','facebook','other')
LANGS=('ar','en','es','fr','ru','hu')
UNKNOWN={'','unknown','und','unk','none','null','undefined','zxx','mul','ismeretlen','qme','qht','qct','qam'}
MIN_LETTERS=45
THRESHOLD=.90
MIN_CELL=5

def language(v):
    v=str(v or '').strip().lower().replace('_','-')
    if v in UNKNOWN:return None
    code=v.split('-')[0]
    return code if re.fullmatch('[a-z]{2,3}',code) else None

def clean(v):
    s=unicodedata.normalize('NFKC',str(v or ''))
    s=re.sub(r'https?://\S+|www\.\S+',' ',s,flags=re.I)
    s=re.sub(r'(?<!\w)@[^\s]+',' ',s)
    s=' '.join(s.split())
    return s if sum(c.isalpha() for c in s)>=MIN_LETTERS else ''

class Sample:
    """Deterministic low-hash sample of distinct cleaned texts; no identifiers."""
    def __init__(self,limit):
        self.limit=limit;self.heap=[];self.keys=set()
    def add(self,text):
        h=int.from_bytes(hashlib.sha256(text.casefold().encode()).digest(),'big')
        if h in self.keys:return
        if len(self.heap)<self.limit:
            heapq.heappush(self.heap,(-h,text));self.keys.add(h)
        elif h < -self.heap[0][0]:
            old,_=heapq.heapreplace(self.heap,(-h,text));self.keys.remove(-old);self.keys.add(h)
    def values(self):
        return [v for _,v in sorted(self.heap,reverse=True)]

def masked(n):
    return n if n==0 or n>=MIN_CELL else None

def summarize(sample,detect,expected=None):
    if not sample:return {'sampled':0,'status':'no_eligible_text'}
    if len(sample)<MIN_CELL:return {'sampled':None,'status':'insufficient_sample'}
    counts=Counter();accepted=agree=errors=0
    for s in sample:
        try:
            code,score=detect(s);code=language(code)
            if code is None or not 0<=score<=1 or score<THRESHOLD:continue
            accepted+=1
            counts[code if code in LANGS else 'other']+=1
            if expected==code:agree+=1
        except Exception:
            errors+=1
    result={'sampled':len(sample),'accepted':masked(accepted),'abstained_or_error':masked(len(sample)-accepted),
            'detector_errors':masked(errors),'accepted_language_counts':{k:masked(counts[k]) for k in (*LANGS,'other')}}
    if expected is not None:
        result['agreement_with_stored_code']=masked(agree)
        result['disagreement_with_stored_code']=masked(accepted-agree)
    return result

def audit(path,detector,unknown_limit=300,known_limit=100):
    if not 5<=unknown_limit<=1000 or not 5<=known_limit<=1000:raise ValueError('sample limit')
    source=Path(path).resolve()
    db=sqlite3.connect(source.as_uri()+'?mode=ro',uri=True)
    stats={p:Counter() for p in PLATFORMS}
    unknown={p:Sample(unknown_limit) for p in PLATFORMS}
    reference={l:Sample(known_limit) for l in LANGS}
    known_eligible=Counter()
    try:
        db.execute('PRAGMA query_only=ON')
        cols={r[1] for r in db.execute('PRAGMA table_info(collected_posts)')}
        if not {'source','text','language','is_noise','is_operational'}<=cols:raise ValueError('source schema')
        all_records=db.execute('SELECT COUNT(*) FROM collected_posts').fetchone()[0]
        for platform,text,raw in db.execute('SELECT source,text,language FROM collected_posts WHERE is_noise=0 AND is_operational=0'):
            p=str(platform or '').strip().lower();p=p if p in PLATFORMS else 'other'
            code=language(raw);st=stats[p];st['in_scope']+=1
            st['known' if code else 'unknown']+=1
            t=clean(text)
            if not t:
                st['short_or_empty']+=1;continue
            st['eligible_known' if code else 'eligible_unknown']+=1
            if code in reference:
                known_eligible[code]+=1;reference[code].add(t)
            elif code is None:unknown[p].add(t)
    finally:
        db.close()
    fields=('in_scope','known','unknown','short_or_empty','eligible_known','eligible_unknown')
    return {
        'method':'existing_language_quality_audit_v1',
        'generated_at':datetime.now(timezone.utc).isoformat(),
        'source_records':all_records,'scope_records':sum(s['in_scope'] for s in stats.values()),
        'minimum_letters':MIN_LETTERS,'score_threshold':THRESHOLD,'unknown_limit_per_platform':unknown_limit,
        'known_limit_per_language':known_limit,'minimum_cell':MIN_CELL,
        'platforms':[{'platform':p,**{f:masked(stats[p][f]) for f in fields},
                      'unknown_text_sample':summarize(unknown[p].values(),detector)} for p in PLATFORMS],
        'stored_language_reference':[{'language':l,'eligible_records':masked(known_eligible[l]),
            **summarize(reference[l].values(),detector,l)} for l in LANGS],
        'new_collection':False,'database_writes':False,'individual_results_exported':False,
        'limitations':['Only non-noise, non-operational stored records; no personal identifiers, texts or links exported.',
            'Deterministic unique-text samples, not a population estimate; known platform labels are references, not verified ground truth.',
            'A detector score is not calibrated confidence or evidence of correctness; mixed or short texts may be wrong.',
            'Counts of 1–4 are suppressed; absence of a displayed cell does not establish zero.',
            'No language fields, narrative state or public dashboard are changed.']
    }

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--db',type=Path,default=Path('database/migration_osint_monitor.db'))
    parser.add_argument('--output',type=Path,required=True)
    a=parser.parse_args()
    from langdetect import detect_langs,DetectorFactory
    DetectorFactory.seed=0
    def detector(t):
        values=detect_langs(t)
        if not values:return None,0.
        return values[0].lang,float(values[0].prob)
    r=audit(a.db,detector)
    r['detector']='langdetect 1.0.9 (deterministic seed 0)'
    out=json.dumps(r,ensure_ascii=False,indent=2)
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(out+'\n',encoding='utf-8')
    print(out)
if __name__=='__main__':main()
