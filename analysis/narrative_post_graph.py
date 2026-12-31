"""Private, read-only record graph using the existing narrative state and metadata."""
from collections import Counter
from datetime import datetime, timezone
from contextlib import closing
import math
import re
from urllib.parse import urlsplit, unquote
from analysis.narrative_store import digest
from analysis.narrative_post_quality import review
from analysis.narrative_engagement_network import dbopen, source_data, attach_metadata

MAX_NODES=60
MAX_EDGES=4000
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
    return ' '.join(text.split())[:1200]

def public_source(platform,url,author):
    """Use only the public account shown by a stored post URL or a stored
    Reddit account label on a public post. No identity resolution or profile lookup."""
    try:
        u=urlsplit(str(url or ''))
        if u.scheme!='https' or not u.hostname or u.username or u.password:return None
        host=u.hostname.lower()
        path=unquote(u.path)
        a=str(author or '').strip().lstrip('@')
        if platform=='x' and host in ('x.com','www.x.com','twitter.com','www.twitter.com','mobile.twitter.com'):
            m=re.fullmatch(r'/([A-Za-z0-9_]{1,15})/status/[0-9]+/?',path)
            if m and m[1].lower() not in ('i','web') and (not a or a.casefold()==m[1].casefold()):return '@'+m[1]
        if platform=='telegram' and host in ('t.me','www.t.me','telegram.me'):
            m=re.fullmatch(r'/(?:s/)?([A-Za-z0-9_]{3,64})/[0-9]+/?',path)
            if m and m[1].lower() not in ('joinchat','c','s','share','proxy') and (not a or a.casefold()==m[1].casefold()):return '@'+m[1]
        if platform=='mastodon':
            m=re.fullmatch(r'/@([A-Za-z0-9_]+(?:@[A-Za-z0-9.\-]+)?)/[0-9]+/?|/users/([A-Za-z0-9_]+)/statuses/[0-9]+/?',path)
            if m:
                name=m[1] or m[2]
                f=name if '@' in name else name+'@'+host
                if not a or a.casefold() in (name.casefold(),f.casefold()):return '@'+f
        if platform=='reddit' and host in ('reddit.com','www.reddit.com','old.reddit.com') and re.match(r'^/r/[^/]+/comments/[A-Za-z0-9]+',path):
            a=re.sub(r'^/?u/','',a,flags=re.I)
            if re.fullmatch(r'[A-Za-z0-9_-]{2,32}',a) and a.lower() not in ('deleted','removed','unknown','none','null','anonymous') and not a.isdigit():return 'u/'+a
    except (ValueError,TypeError):pass
    return None

def build(source,state,members,algorithm,normalize,quality_review=review):
    with closing(dbopen(source)) as db:
        posts,mast=source_data(db)
        attach_metadata(db,posts,mast)
        candidates={}
        cols={r[1] for r in db.execute('PRAGMA table_info(collected_posts)')}
        author_col='author' if 'author' in cols else 'NULL'
        collected_col=next((c for c in ('last_collected_at','collected_at','first_collected_at') if c in cols),'NULL')
        latest=None
        if collected_col!='NULL':
            row=db.execute('SELECT '+collected_col+' FROM collected_posts WHERE julianday('+collected_col+') IS NOT NULL ORDER BY julianday('+collected_col+') DESC LIMIT 1').fetchone()
            latest=timestamp(row[0]) if row else None
        for platform,ident,raw,published,url,author,collected in db.execute('SELECT lower(trim(source)),source_post_id,text,published_at,url,'+author_col+','+collected_col+' FROM collected_posts WHERE is_noise=0 AND is_operational=0'):
            if not ident or not isinstance(raw,str):continue
            k=digest([platform,str(ident)])
            if k not in members or k not in posts or digest(normalize(raw))!=members[k]:continue
            ts=timestamp(published)
            if ts:candidates[k]={**posts[k],'time':ts,'excerpt':excerpt(raw),'source_label':public_source(platform,url,author),'collected_at':timestamp(collected),'truncated':len(' '.join(raw.split()))>1200}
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
    # Prioritize actual references, then recently published eligible records.
    selected=set()
    ordered=sorted(edges,key=lambda e:(PRIORITY[e[2]],candidates[e[0]]['time'],candidates[e[1]]['time'],e))
    for a,b,kind in ordered:
        if kind=='semantic':continue
        if len(selected|{a,b})<=MAX_NODES:selected.update((a,b))
    for k in sorted(keys-selected,key=lambda k:(candidates[k]['time'],k),reverse=True):
        if len(selected)>=MAX_NODES:break
        selected.add(k)
    nodes=sorted(selected,key=lambda k:(candidates[k]['time'],k))
    ids={k:'P'+str(i+1).zfill(2) for i,k in enumerate(nodes)}
    out_nodes=[{'id':ids[k],'platform':candidates[k]['platform'],'time':candidates[k]['time'],'excerpt':candidates[k]['excerpt'],'source_label':candidates[k]['source_label'],'collected_at':candidates[k]['collected_at'],'truncated':candidates[k]['truncated'],'metrics':candidates[k]['metrics'],'meta':candidates[k]['meta']} for k in nodes]
    out_edges=[{'from':ids[a],'to':ids[b],'kind':kind,'score':edges[a,b,kind]} for a,b,kind in ordered if a in selected and b in selected]
    # All selected pairs, not the old global first-180 truncation.
    out_edges,quality=quality_review(out_nodes,out_edges)
    return {'status':'ok','eligible':len(keys),'group_size':len(members),'connected':len({k for e in out_edges for k in (e['from'],e['to'])}),
            'latest_collected_at':latest,'metadata_eligible':sum(bool(candidates[k]['meta']) for k in keys),'edge_totals':dict(Counter(e['kind'] for e in out_edges)), 'edges_available':len(out_edges),
            'quality':quality,'nodes':out_nodes,'edges':out_edges[:MAX_EDGES]}
