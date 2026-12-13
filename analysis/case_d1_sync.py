"""V19.3.3: resumable D1 import with UTC normalization and diagnostics."""
import argparse
import hashlib
import json
import os
import sqlite3
import urllib.request
import urllib.error
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def utc(value):
    if not value:
        return None
    try:
        d = datetime.fromisoformat(str(value).strip().replace('Z', '+00:00'))
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return d.astimezone(timezone.utc).isoformat()
    except (ValueError, TypeError):
        return None


COLS = 'post_key platform published_at collected_at language text source_url fingerprint topic region narrative_id updated_at'.split()


def records(db):
    counts = Counter()
    with sqlite3.connect(Path(db).resolve().as_uri()+'?mode=ro', uri=True) as con:
        con.row_factory = sqlite3.Row
        for r in con.execute('SELECT source,source_post_id,published_at,first_collected_at,language,text,url,is_noise FROM collected_posts ORDER BY id'):
            counts['total'] += 1
            p = str(r['source'] or '').strip().lower()
            t = utc(r['published_at'])
            if r['is_noise'] != 0:
                counts['excluded_noise_or_unknown'] += 1
            elif p not in ('x','reddit','mastodon','telegram'):
                counts['excluded_platform'] += 1
            elif not t:
                counts['excluded_invalid_date'] += 1
            elif t < '2026-06-01':
                counts['excluded_before_start'] += 1
            elif not r['source_post_id']:
                counts['excluded_missing_id'] += 1
            elif not str(r['text'] or '').strip():
                counts['excluded_empty_text'] += 1
            else:
                counts['eligible'] += 1
                yield [digest([p,str(r['source_post_id'])]),p,t,utc(r['first_collected_at']),r['language'],r['text'],r['url'],None,None,None,None]
    print('Selection diagnostics:',json.dumps(dict(counts),sort_keys=True),flush=True)


class D1:
    def __init__(self):
        token, account, database = (os.environ[k].strip() for k in ('CF_TOKEN','CF_ACCOUNT','CF_DATABASE'))
        if not all((token,account,database)):
            raise RuntimeError('Missing Cloudflare credentials')
        self.url = f'https://api.cloudflare.com/client/v4/accounts/{account}/d1/database/{database}/query'
        self.headers = {'Authorization':'Bearer '+token,'Content-Type':'application/json'}

    def query(self, sql, params=()):
        for attempt in range(5):
            req = urllib.request.Request(self.url, data=json.dumps({'sql':sql,'params':list(params)}).encode(), headers=self.headers, method='POST')
            try:
                with urllib.request.urlopen(req,timeout=60) as response:
                    d=json.load(response)
                if not d.get('success') or not d.get('result') or not all(x.get('success') for x in d['result']):
                    raise RuntimeError('D1 query failed')
                return d['result'][0].get('results',[])
            except urllib.error.HTTPError as e:
                if e.code not in (429,500,502,503,504) or attempt==4:
                    raise RuntimeError(f'D1 HTTP {e.code}') from None
            except (urllib.error.URLError,TimeoutError):
                if attempt==4:
                    raise RuntimeError('D1 connection failed') from None
            time.sleep(2**attempt)


def sync(rows, api):
    now=datetime.now(timezone.utc).isoformat()
    for i in range(0,len(rows),8):
        batch=rows[i:i+8]
        fields=COLS[1:7]
        update=','.join(f'{c}=excluded.{c}' for c in fields)+',updated_at=excluded.updated_at'
        changed=' OR '.join(f'case_posts.{c} IS NOT excluded.{c}' for c in fields)
        sql=f"INSERT INTO case_posts ({','.join(COLS)}) VALUES "+','.join('('+','.join(['?']*12)+')' for _ in batch)+f' ON CONFLICT(post_key) DO UPDATE SET {update} WHERE {changed}'
        api.query(sql,[v for r in batch for v in [*r,now]])
        if i%800==0 or i+8>=len(rows):
            print(f'Processed {min(i+8,len(rows))}/{len(rows)}',flush=True)


def main():
    p=argparse.ArgumentParser();p.add_argument('--db',default='database/migration_osint_monitor.db');p.add_argument('--apply',action='store_true');p.add_argument('--limit',type=int,default=0);a=p.parse_args()
    if a.limit<0: p.error('Invalid limit')
    rows=list({r[0]:r for r in records(a.db)}.values())
    if not rows: raise SystemExit('No eligible records')
    print('Eligible unique posts:',len(rows))
    if a.limit: rows=rows[:a.limit]
    print('Selected:',len(rows))
    if not a.apply: print('Dry run: no upload');return
    api=D1();print('D1 before:',api.query('SELECT COUNT(*) AS n FROM case_posts')[0]['n']);sync(rows,api);print('D1 after:',api.query('SELECT COUNT(*) AS n FROM case_posts')[0]['n'])

if __name__=='__main__': main()
