"""V19.5.1: read-only case investigation; local/private output only."""
import argparse
import hashlib
import json
import re
import sqlite3
import unicodedata
from pathlib import Path
from urllib.parse import urlsplit

URL = re.compile(r'https?://[^\s<>"\']+', re.I)
def digest(v):
    return hashlib.sha256(json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def normalize(s):
    s=unicodedata.normalize('NFKC',str(s or '')).casefold()
    return ' '.join(re.sub(r'[^\w\s]',' ',URL.sub(' ',s),flags=re.UNICODE).split())
def urls(s):
    out=set()
    for raw in URL.findall(str(s or '')):
        try:
            u=urlsplit(raw.rstrip('.,;!?)]}'))
            if u.hostname and not u.username and not u.password:
                out.add((u.hostname.lower(),u.port,u.path.rstrip('/') or '/',u.query))
        except ValueError: pass
    return out

def connect(path):
    c=sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True)
    c.row_factory=sqlite3.Row
    return c

def investigate(query,source,state,scope):
    n=normalize(query); links=urls(query)
    if not n and not links: raise ValueError('Empty query')
    matches={}; posts={}
    with connect(source) as db:
        for r in db.execute('SELECT source,source_post_id,text,url,published_at,first_collected_at,language FROM collected_posts WHERE is_noise=0'):
            if not r['source_post_id']: continue
            k=digest([str(r['source']).strip().lower(),str(r['source_post_id'])]); posts[k]=dict(r)
            reasons=[]
            if n and n==normalize(r['text']): reasons.append('exact_normalized_text')
            if links & (urls(r['text'])|urls(r['url'])): reasons.append('shared_url')
            if reasons: matches[k]=reasons
    groups=set(); related={}; timelines={}
    with connect(state) as db:
        scopes=[r[0] for r in db.execute('SELECT DISTINCT scope FROM narrative_members')]
        if scope is None:
            if len(scopes)!=1: raise ValueError('Specify --scope; multiple or missing narrative scopes')
            scope=scopes[0]
        if scope not in scopes: raise ValueError('Unknown scope')
        for k in matches:
            for r in db.execute('SELECT cluster_id FROM narrative_members WHERE scope=? AND post_key=?',(scope,k)): groups.add(r[0])
        for g in sorted(groups):
            for r in db.execute('SELECT post_key FROM narrative_members WHERE scope=? AND cluster_id=?',(scope,g)):
                related.setdefault(r[0],[]).append(g)
            timelines[g]=[json.loads(r[0]) for r in db.execute('SELECT payload FROM narrative_timelines WHERE scope=? AND cluster_id=?',(scope,g))]
    keys=set(matches)|set(related)
    return {'version':'19.5.1','scope':scope,'direct_matches':len(matches),'related_groups':len(groups),'missing_source_records':len(keys-set(posts)), 'posts':[{'post_key':k,'reasons':matches.get(k,[]),'narrative_ids':related.get(k,[]),**posts[k]} for k in sorted(keys & set(posts),key=lambda k:(str(posts[k]['published_at']),k))], 'timelines':timelines,'limitations':['Shared URL or narrative membership does not prove direct sharing or causality.','No new semantic embedding is calculated in this version.','Timeline versions may differ; no automatic version selection.']}

def main():
    p=argparse.ArgumentParser();p.add_argument('--input',required=True,type=Path);p.add_argument('--db',required=True);p.add_argument('--store',required=True);p.add_argument('--scope');p.add_argument('--output',required=True,type=Path);a=p.parse_args()
    result=investigate(a.input.read_text(encoding='utf-8'),a.db,a.store,a.scope)
    with a.output.open('x',encoding='utf-8') as f: json.dump(result,f,ensure_ascii=False,indent=2)
    print('Direct matches:',result['direct_matches'],'Narratives:',result['related_groups'])
if __name__=='__main__': main()
