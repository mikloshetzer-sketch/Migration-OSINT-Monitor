"""Read-only case analysis; results sent only to authenticated Worker."""
import os,json,re,urllib.request,urllib.error,sys
from pathlib import Path
from collections import Counter
from importlib.metadata import version
import numpy as np
from analysis.case_investigation import connect,digest,urls
from analysis.bot_coordination import normalize
from analysis.narrative_similarity import MODEL

def api(path,data=None):
    req=urllib.request.Request(os.environ['CASE_WORKER_URL'].rstrip('/')+path,data=None if data is None else json.dumps(data).encode(),headers={'Authorization':'Bearer '+os.environ['CASE_BRIDGE_SECRET'],'Content-Type':'application/json','User-Agent':'Case-Intelligence/19.6.1','Accept':'application/json'})
    with urllib.request.urlopen(req,timeout=60) as r:return json.load(r)

def analyze(query,source,state,threshold=.85):
    print("Stage: source database", flush=True)
    n=normalize(query); links=urls(query); posts={}; reasons={}; scores={}; labels={}; timelines=[]; pairs=Counter()
    with connect(source) as db:
        for r in db.execute('SELECT source,source_post_id,text,url,published_at,first_collected_at,language FROM collected_posts WHERE is_noise=0'):
            if not r['source_post_id']:continue
            k=digest([str(r['source']).strip().lower(),str(r['source_post_id'])]); posts[k]=dict(r)
            why=[]
            if n and n==normalize(r['text']):why.append('Pontos szöveg')
            if links & (urls(r['text'])|urls(r['url'])):why.append('Azonos URL')
            if why:reasons[k]=why
    print("Stage: narrative database and model compatibility", flush=True)
    with connect(state) as db:
        revision=(Path(state).parent/'model-revision.txt').read_text().strip()
        if not re.fullmatch('[0-9a-f]{40}',revision):raise ValueError('revision')
        mk=digest([MODEL,revision,'normalize-v18.2','unit-float32',version('sentence-transformers'),version('transformers'),version('torch')])
        alg=digest(['exact-semantic-v1',mk,72,.85]); scope=digest(['anchor-v1',alg])
        if not db.execute('SELECT 1 FROM narrative_members WHERE scope=? LIMIT 1',(scope,)).fetchone():raise ValueError('Incompatible narrative scope')
        covered=0
        if len(n)>=45:
            print("Stage: semantic model loading and encoding", flush=True)
            from sentence_transformers import SentenceTransformer
            q=np.asarray(SentenceTransformer(MODEL,revision=revision,device='cpu',trust_remote_code=False).encode([n],normalize_embeddings=True,show_progress_bar=False)[0],dtype=np.float32)
            q/=np.linalg.norm(q)
            cur=db.execute('SELECT p.post_key,p.fingerprint,e.dimensions,e.vector FROM processed_posts p JOIN semantic_embeddings e ON p.fingerprint=e.fingerprint WHERE e.model_key=?',(mk,))
            while rows:=cur.fetchmany(1024):
                valid=[r for r in rows if r[0] in posts and digest(normalize(posts[r[0]]['text']))==r[1]]
                if not valid:continue
                m=np.stack([np.frombuffer(r[3],dtype='<f4') for r in valid]); norms=np.linalg.norm(m,axis=1)
                if m.shape[1]!=len(q) or not np.isfinite(m).all() or np.any(norms==0):raise ValueError('Invalid vectors')
                covered+=len(valid)
                for r,s in zip(valid,(m/norms[:,None])@q):
                    if s>=threshold:scores[r[0]]=min(1.,float(s));reasons.setdefault(r[0],[]).append('Szemantikai jelölt')
            if not covered:raise ValueError('No compatible vectors')
        print("Stage: narrative expansion", flush=True)
        groups=set()
        for k in reasons:groups.update(r[0] for r in db.execute('SELECT cluster_id FROM narrative_members WHERE scope=? AND post_key=?',(scope,k)))
        # Reuse published timeline snapshot only when matching stored cluster membership.
        for g in sorted(groups):
            members=[r[0] for r in db.execute('SELECT post_key FROM narrative_members WHERE scope=? AND cluster_id=?',(scope,g))]
            for k in members:
                if k in posts:reasons.setdefault(k,[]).append('Narratívakapcsolat');labels.setdefault(k,[]).append(g)
            rows=db.execute('SELECT payload FROM narrative_timelines WHERE scope=? AND cluster_id=?',(scope,g)).fetchall()
            if len(rows)==1:timelines.append(json.loads(rows[0][0]))
        selected=set(reasons)
        for a,b,kind in db.execute('SELECT left_key,right_key,kind FROM matched_pairs WHERE algorithm_key=?',(alg,)):
            if a in selected and b in selected:pairs[kind]+=1
    ordered=sorted(reasons,key=lambda k:(str(posts[k]['published_at']),k))
    counts=Counter(posts[k]['source'] for k in ordered); langs=Counter(posts[k]['language'] or 'unknown' for k in ordered)
    first={}
    for k in ordered:first.setdefault(posts[k]['source'],posts[k]['published_at'])
    evidence=[dict(platform=posts[k]['source'],published_at=posts[k]['published_at'],language=posts[k]['language'],url=posts[k]['url'],text=(posts[k]['text'] or '')[:1800],reasons=reasons[k],score=scores.get(k),narratives=labels.get(k,[])) for k in ordered[:100]]
    return dict(total=len(ordered),covered=covered,semantic=len(scores),platforms=dict(counts),languages=dict(langs),first=first,groups=len(groups),pairs=dict(pairs),timelines=timelines[:30],evidence=evidence,limitations='A hasonlóság és narratívakapcsolat nem bizonyít átvételt vagy bottevékenységet. A vektorlefedettség részleges lehet; URL-only bemenetnél nincs szemantikai keresés. Legfeljebb 100 forrás és 30 narratíva jelenik meg. A nyelv a tárolt címke.')

def diagnostic(stage, exc):
    # Never print exception messages, response bodies, request headers or input.
    info = {'stage': stage, 'exception': type(exc).__name__}
    if isinstance(exc, urllib.error.HTTPError):
        info['http_status'] = exc.code
    elif isinstance(exc, urllib.error.URLError):
        info['reason_type'] = type(exc.reason).__name__
    tb = exc.__traceback__
    while tb and tb.tb_next:
        tb = tb.tb_next
    if tb:
        info['module'] = Path(tb.tb_frame.f_code.co_filename).name
        info['line'] = tb.tb_lineno
    print('Case diagnostic: '+json.dumps(info), flush=True)

def main():
    job=os.environ.get('CASE_JOB',''); source='database/migration_osint_monitor.db'; state=Path(os.environ['RUNNER_TEMP'])/'narrative-state/narrative_intelligence.db'
    stage='local smoke test'
    try:
        if not job:
            result=analyze('https://elfarodeceuta.es/',source,state);print('Smoke test:',result['total']);return
        stage='retrieve Cloudflare job'
        print('Stage: '+stage, flush=True)
        query=api('/internal/job/'+job)['query']
        if not isinstance(query,str) or not query.strip():raise ValueError('Invalid query')
        stage='analyze case'
        print('Stage: '+stage, flush=True)
        result=analyze(query,source,state)
        stage='return Cloudflare result'
        print('Stage: '+stage, flush=True)
        api('/internal/result/'+job,{'result':result})
        print('Case completed:',result['total'])
    except Exception as exc:
        diagnostic(stage,exc)
        if job:
            try:api('/internal/result/'+job,{'error':True})
            except Exception as notify_exc:diagnostic('notify Cloudflare of failure',notify_exc)
        raise SystemExit(1) from None
if __name__=='__main__':main()
