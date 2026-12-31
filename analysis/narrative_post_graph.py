"""Private, read-only record graph using the existing narrative state and metadata."""
from collections import Counter
from datetime import datetime, timezone
from contextlib import closing
import math
import re
from analysis.narrative_store import digest
from analysis.narrative_engagement_network import dbopen, source_data, attach_metadata

MAX_NODES=60
MAX_EDGES=180
KINDS=('share','quote','reply','reported_reference','exact','semantic')
PRIORITY={k:i for i,k in enumerate(KINDS)}

def timestamp(value):
    try:
        dt=datetime.fromisoformat(str(value).replace('Z','+00:00'))
        if dt.tzinfo is None:dt=dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat(timespec='seconds')
    except (ValueError,TypeError,OverflowError):return None

def excerpt(text):
    # Content only: avoid explicit user handles, contact details and embedded URLs.
    text=re.sub(r'https?://\S+|www\.\S+|[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}|(?<!\w)@[\w.\-]+(?:@[\w.\-]+)?|(?<!\w)\+?\d[\d ()\-]{7,}\d', '[…]',text)
    return ' '.join(text.split())[:240]

def build(source,state,members,algorithm,normalize):
    with closing(dbopen(source)) as db:
        posts,mast=source_data(db)
        attach_metadata(db,posts,mast)
        candidates={}
        for platform,ident,raw,published in db.execute('SELECT lower(trim(source)),source_post_id,text,published_at FROM collected_posts WHERE is_noise=0 AND is_operational=0'):
            if not ident or not isinstance(raw,str):continue
            k=digest([platform,str(ident)])
            if k not in members or k not in posts or digest(normalize(raw))!=members[k]:continue
            ts=timestamp(published)
            if ts:candidates[k]={**posts[k],'time':ts,'excerpt':excerpt(raw)}
    keys=set(candidates)
    edges={}
    for k,p in candidates.items():
        for kind,target in p['links']:
            if target in keys and k!=target and kind in PRIORITY:
                edges[(target,k,kind)]=None
    with closing(dbopen(state)) as db:
        # Compatible state only; avoid inferring links from transitive membership.
        for a,b,kind,score in db.execute('SELECT left_key,right_key,kind,score FROM matched_pairs WHERE algorithm_key=?',(algorithm,)):
            if kind=='exact_text':kind='exact'
            if a in keys and b in keys and a!=b and kind in ('exact','semantic') and isinstance(score,(int,float)) and math.isfinite(score) and 0<=score<=1:
                if kind=='semantic' and score<.85:continue
                if kind=='exact' and members[a]!=members[b]:continue
                edges[(a,b,kind)]=float(score)
    # Exact evidence supersedes semantic on the same pair.
    for a,b,kind in list(edges):
        if kind=='semantic' and (a,b,'exact') in edges:del edges[a,b,kind]
    ordered=sorted(edges,key=lambda e:(PRIORITY[e[2]],candidates[e[0]]['time'],candidates[e[1]]['time'],e))
    selected=set(); shown=[]
    for a,b,kind in ordered:
        if len(shown)>=MAX_EDGES:break
        if len(selected|{a,b})>MAX_NODES:continue
        selected.update((a,b));shown.append((a,b,kind))
    # No connected edge: explicitly display no network, not an invented relationship.
    nodes=sorted(selected,key=lambda k:(candidates[k]['time'],k))
    ids={k:'P'+str(i+1).zfill(2) for i,k in enumerate(nodes)}
    return {'status':'ok','eligible':len(keys),'group_size':len(members),'connected':len({k for a,b,_ in edges for k in (a,b)}),
            'edge_totals':dict(Counter(e[2] for e in edges)), 'edges_available':len(edges),
            'nodes':[{'id':ids[k],'platform':candidates[k]['platform'],'time':candidates[k]['time'],'excerpt':candidates[k]['excerpt'],'metrics':candidates[k]['metrics'],'meta':candidates[k]['meta']} for k in nodes],
            'edges':[{'from':ids[a],'to':ids[b],'kind':kind,'score':edges[a,b,kind]} for a,b,kind in shown]}
