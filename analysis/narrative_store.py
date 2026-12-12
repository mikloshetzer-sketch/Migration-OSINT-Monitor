"""Private persistent storage primitives for narrative analysis V18.6.1.
No network calls, no modification of the collection database.
"""
import sqlite3
import hashlib
import json
import math
import struct
from pathlib import Path
from contextlib import contextmanager
from datetime import datetime, timezone

SCHEMA = 1
DEFAULT_DB = Path(__file__).resolve().parents[1] / 'database/narrative_intelligence.db'

def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()

def utcnow():
    return datetime.now(timezone.utc).isoformat()

class NarrativeStore:
    def __init__(self, path=DEFAULT_DB):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=60)
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA synchronous=FULL')
        version = self.db.execute('PRAGMA user_version').fetchone()[0]
        if version not in (0, SCHEMA):
            self.db.close()
            raise ValueError(f'Unsupported schema: {version}')
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS processed_posts (
          post_key TEXT PRIMARY KEY, fingerprint TEXT NOT NULL,
          published_at TEXT NOT NULL, platform TEXT NOT NULL,
          language TEXT, collected_at TEXT, updated_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS semantic_embeddings (
          fingerprint TEXT NOT NULL, model_key TEXT NOT NULL,
          dimensions INTEGER NOT NULL, vector BLOB NOT NULL,
          PRIMARY KEY(fingerprint, model_key));
        CREATE TABLE IF NOT EXISTS matched_pairs (
          left_key TEXT REFERENCES processed_posts(post_key) ON DELETE CASCADE,
          right_key TEXT REFERENCES processed_posts(post_key) ON DELETE CASCADE,
          algorithm_key TEXT NOT NULL, kind TEXT NOT NULL, score REAL NOT NULL,
          CHECK(left_key < right_key), PRIMARY KEY(left_key,right_key,algorithm_key,kind));
        CREATE INDEX IF NOT EXISTS pair_right ON matched_pairs(right_key);
        CREATE TABLE IF NOT EXISTS comparison_state (
          post_key TEXT REFERENCES processed_posts(post_key) ON DELETE CASCADE,
          algorithm_key TEXT NOT NULL, PRIMARY KEY(post_key,algorithm_key));
        CREATE TABLE IF NOT EXISTS classification_cache (
          fingerprint TEXT NOT NULL, rules_key TEXT NOT NULL, payload TEXT NOT NULL,
          PRIMARY KEY(fingerprint,rules_key));
        CREATE TABLE IF NOT EXISTS processing_history (
          run_id TEXT PRIMARY KEY, started_at TEXT NOT NULL, finished_at TEXT,
          status TEXT NOT NULL, details TEXT);
        CREATE TABLE IF NOT EXISTS analysis_metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        ''')
        self.db.execute(f'PRAGMA user_version={SCHEMA}')
        self.db.commit()

    @contextmanager
    def transaction(self):
        with self.db:
            yield self

    def upsert_post(self, platform, source_id, normalized_text, published_at, language=None, collected_at=None):
        if not platform or not source_id or not published_at:
            raise ValueError('Missing post identity or publication timestamp')
        platform = platform.lower()
        key = digest([platform, str(source_id)])
        fp = digest(normalized_text)
        old = self.db.execute('SELECT fingerprint,published_at,language,collected_at FROM processed_posts WHERE post_key=?',(key,)).fetchone()
        changed = old is None or old != (fp,published_at,language,collected_at)
        if changed:
            # Invalidate affected edges and completion markers. A future runner must
            # compare dirty posts against ALL eligible historical neighbours.
            self.db.execute('DELETE FROM matched_pairs WHERE left_key=? OR right_key=?',(key,key))
            self.db.execute('DELETE FROM comparison_state WHERE post_key=?',(key,))
            self.db.execute('''INSERT INTO processed_posts VALUES(?,?,?,?,?,?,?)
              ON CONFLICT(post_key) DO UPDATE SET fingerprint=excluded.fingerprint,
              published_at=excluded.published_at,platform=excluded.platform,language=excluded.language,
              collected_at=excluded.collected_at,updated_at=excluded.updated_at''',
              (key,fp,published_at,platform,language,collected_at,utcnow()))
        return key, fp, changed

    def remove_post(self, key):
        self.db.execute('DELETE FROM processed_posts WHERE post_key=?',(key,))

    def put_embedding(self, fingerprint, model_key, vector):
        values = tuple(float(x) for x in vector)
        if not values or not all(math.isfinite(x) for x in values) or not any(values):
            raise ValueError('Invalid embedding')
        blob = struct.pack(f'<{len(values)}f', *values)
        self.db.execute('INSERT OR REPLACE INTO semantic_embeddings VALUES(?,?,?,?)', (fingerprint,model_key,len(values),blob))

    def get_embedding(self, fingerprint, model_key):
        row = self.db.execute('SELECT dimensions,vector FROM semantic_embeddings WHERE fingerprint=? AND model_key=?',(fingerprint,model_key)).fetchone()
        return None if row is None else struct.unpack(f'<{row[0]}f',row[1])

    def put_pair(self, a, b, algorithm_key, kind, score):
        if a == b or not math.isfinite(score) or not 0 <= score <= 1:
            raise ValueError('Invalid pair')
        a,b = sorted((a,b))
        self.db.execute('INSERT OR REPLACE INTO matched_pairs VALUES(?,?,?,?,?)',(a,b,algorithm_key,kind,score))

    def mark_compared(self, key, algorithm_key):
        self.db.execute('INSERT OR IGNORE INTO comparison_state VALUES(?,?)',(key,algorithm_key))

    def pending(self, algorithm_key):
        return [r[0] for r in self.db.execute('''SELECT p.post_key FROM processed_posts p
          WHERE NOT EXISTS(SELECT 1 FROM comparison_state c WHERE c.post_key=p.post_key AND c.algorithm_key=?) ORDER BY p.published_at,p.post_key''',(algorithm_key,))]

    def put_classification(self, fingerprint, rules_key, payload):
        self.db.execute('INSERT OR REPLACE INTO classification_cache VALUES(?,?,?)',(fingerprint,rules_key,json.dumps(payload,ensure_ascii=False)))

    def get_classification(self, fingerprint, rules_key):
        row=self.db.execute('SELECT payload FROM classification_cache WHERE fingerprint=? AND rules_key=?',(fingerprint,rules_key)).fetchone()
        return json.loads(row[0]) if row else None

    def start_run(self, run_id):
        self.db.execute('INSERT INTO processing_history(run_id,started_at,status) VALUES(?,?,?)',(run_id,utcnow(),'running'))

    def finish_run(self, run_id, success, details=None):
        self.db.execute('UPDATE processing_history SET finished_at=?,status=?,details=? WHERE run_id=?',(utcnow(),'success' if success else 'failed',json.dumps(details),run_id))

    def backup(self, destination):
        self.db.commit()
        with sqlite3.connect(destination) as target:
            self.db.backup(target)
            if target.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise RuntimeError('Backup integrity failure')

    def close(self):
        self.db.close()


def self_test():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/'test.db'
        s=NarrativeStore(path)
        with s.transaction():
            a,f,_=s.upsert_post('X','1','text','2026-06-01T00:00:00Z')
            b,g,_=s.upsert_post('reddit','2','other','2026-06-01T01:00:00Z')
            s.put_embedding(f,'model@revision',[1,2,3])
            s.put_pair(a,b,'algorithm1','semantic',.9)
            s.put_pair(b,a,'algorithm1','semantic',.9)
            s.mark_compared(a,'algorithm1'); s.mark_compared(b,'algorithm1')
            assert not s.pending('algorithm1')
        s.close(); s=NarrativeStore(path)
        assert s.get_embedding(f,'model@revision') == (1.,2.,3.)
        assert s.get_embedding(f,'model@other') is None
        assert s.db.execute('SELECT count(*) FROM matched_pairs').fetchone()[0]==1
        with s.transaction():
            assert not s.upsert_post('X','1','text','2026-06-01T00:00:00Z')[2]
            s.upsert_post('X','1','changed','2026-06-01T00:00:00Z')
            assert s.pending('algorithm1') == [a]
            assert s.db.execute('SELECT count(*) FROM matched_pairs').fetchone()[0]==0
        s.backup(Path(tmp)/'backup.db'); s.close()
    print('V18.6.1 storage self-test PASS',flush=True)

if __name__ == '__main__':
    import argparse
    p=argparse.ArgumentParser(); p.add_argument('--self-test',action='store_true'); args=p.parse_args()
    if args.self_test: self_test()
    else: p.error('Use --self-test; integration runner is not installed yet.')
