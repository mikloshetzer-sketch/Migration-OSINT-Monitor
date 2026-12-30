"""Read-only inventory of stored native share metadata. No raw records exported."""
import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from database.native_share_metadata import summarize_x_native_posts, summarize_telegram_native_posts
from analysis.mastodon_native_metadata import summary as mastodon_native_summary

PLATFORMS=('X','REDDIT','MASTODON','TELEGRAM','FACEBOOK')
CANDIDATES={'referenced_tweets','reposted_post_ids','quoted_post_ids','post_type','is_repost','is_quote','is_reply','crosspost_parent','reblog','forwards','forward_count','forward_from','public_metrics','raw_json','raw_data','raw_payload','metadata_json'}
COLS=('observations','native_original','native_repost','native_quote','native_reply','native_type_unknown','forwards_known','forwards_positive','forwards_sum')


def audit(path):
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True)) as db:
        db.execute('PRAGMA query_only=ON')
        tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if 'collected_posts' not in tables:raise ValueError('missing collected_posts')
        found={}
        for table in sorted(tables):
            # SQLite identifier quoting; output only fixed allowlisted field names.
            quoted='"'+table.replace('"','""')+'"'
            columns={r[1].lower() for r in db.execute('PRAGMA table_info('+quoted+')')}
            fields=sorted(columns&CANDIDATES)
            if fields and table in ('collected_posts','posts','influence_signals','collector_health_runs','collector_query_stats'):
                found[table]=fields
        totals=dict(db.execute('SELECT upper(source), count(*) FROM collected_posts GROUP BY upper(source)'))
        aggregates={}
        if 'native_share_run_v1' in tables:
            q='SELECT platform,count(*),'+','.join('SUM('+k+')' for k in COLS)+' FROM native_share_run_v1 GROUP BY platform'
            for row in db.execute(q):
                if row[0] in ('X','TELEGRAM'):
                    aggregates[row[0]]={'run_platform_rows':row[1],**dict(zip(COLS,row[2:]))}
        return {'schema_version':1,'scope':'stored_metadata_inventory_public_aggregate','database_records':sum(totals.values()),'platform_records':{p:totals.get(p,0) for p in PLATFORMS},'known_candidate_columns':found,'aggregate_share_table_present':'native_share_run_v1' in tables,'share_observation_totals':aggregates,'native_x_post_metadata':summarize_x_native_posts(db),'native_mastodon_post_metadata':mastodon_native_summary(db),'native_telegram_post_metadata':summarize_telegram_native_posts(db),'historic_native_relationships_reconstructed':False,'verified_individual_reposts':False,'limitations':['Presence of columns is not proof of available original API responses or valid metadata.','Aggregate observations may repeat across monitor runs; they are not unique posts or actual share chains.','Telegram forward count sums are snapshots, not unique forwards.','No additional collection or database update.']}


def main():
    p=argparse.ArgumentParser();p.add_argument('--db',default='database/migration_osint_monitor.db');p.add_argument('--output',required=True,type=Path);a=p.parse_args()
    result=audit(a.db);a.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');print(json.dumps(result,ensure_ascii=False,indent=2))
if __name__=='__main__':main()

