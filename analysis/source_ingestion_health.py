"""One aggregate quality/status export from the existing monitor database."""
import argparse
import json
import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from database.native_share_metadata import summarize_x_native_posts, summarize_telegram_native_posts
from analysis.mastodon_native_metadata import summary as mastodon_native_summary
from scripts.inoreader_metadata_audit import safe_report as safe_facebook_metadata_audit
from scripts.inoreader_native_metadata import summary as inoreader_metadata_summary

DB=Path("database/migration_osint_monitor.db")
TABLE="source_ingestion_attempt_v1"
DDL=f"""CREATE TABLE IF NOT EXISTS {TABLE} (
  run_id TEXT NOT NULL, provider TEXT NOT NULL, attempted_at TEXT NOT NULL,
  status TEXT NOT NULL, report_json TEXT,
  PRIMARY KEY(run_id,provider))"""
PROVIDERS=("inoreader","facebook_apify")
STATUSES=("SUCCESS","FAILED","NOT_CONFIGURED","SKIPPED_RETRY","EMPTY_SAMPLE","PARTIAL_EMPTY_SAMPLE")
PLATFORMS=("X","REDDIT","MASTODON","TELEGRAM","FACEBOOK")
FIELDS=("items_returned","invalid_items","nonempty_summary_text","summary_at_least_100_chars","nonempty_title",
        "published_field_present","ingestion_timestamp_present","canonical_http_link_present")


def connect(path,mode="ro"):
    return sqlite3.connect(Path(path).resolve().as_uri()+"?mode="+mode,uri=True)


def safe_report(report):
    """Only numeric anonymous fields; the full sample is separately schema-checked."""
    if not isinstance(report,dict) or report.get("provider")!="inoreader" or report.get("schema_version")!=2 or report.get("content_saved") is not False or report.get("credentials_saved") is not False:
        raise ValueError("Invalid sample")
    result={}
    for key in ("sources_tested","sources_available","sample_limit_per_source","sources_with_records","sources_with_text","arabic_script_sample_texts",*FIELDS):
        n=report.get(key)
        if type(n) is not int or n<0 or n>100000:
            raise ValueError("Invalid aggregate")
        result[key]=n
    if not 1<=result["sources_tested"]<=15 or not result["sources_tested"]<=result["sources_available"] or not 1<=result["sample_limit_per_source"]<=10 or result["items_returned"]>result["sources_tested"]*result["sample_limit_per_source"]:
        raise ValueError("Invalid sample bounds")
    if result["invalid_items"]>result["items_returned"] or any(result[k]>result["items_returned"]-result["invalid_items"] for k in FIELDS[2:]):
        raise ValueError("Invalid counts")
    if result["arabic_script_sample_texts"]>result["nonempty_summary_text"]:raise ValueError("Invalid script count")
    return result


def record(path, run_id, provider, status, report=None, now=None):
    if not re.fullmatch(r"[0-9]{1,30}",str(run_id)) or provider not in PROVIDERS or status not in STATUSES:
        raise ValueError("Invalid receipt")
    if report is not None and (provider!="inoreader" or status not in ("SUCCESS","EMPTY_SAMPLE","PARTIAL_EMPTY_SAMPLE")):
        raise ValueError("Unexpected report")
    if provider=="inoreader" and status in ("SUCCESS","EMPTY_SAMPLE","PARTIAL_EMPTY_SAMPLE") and report is None:
        raise ValueError("Missing sample")
    data=json.dumps(safe_report(report),sort_keys=True) if report is not None else None
    with closing(connect(path,"rw")) as db, db:
        db.execute(DDL)
        db.execute(f"INSERT OR IGNORE INTO {TABLE}(run_id,provider,attempted_at,status,report_json) VALUES(?,?,?,?,?)",
            (str(run_id),provider,(now or datetime.now(timezone.utc)).isoformat(),status,data))


def export(path, now=None):
    with closing(connect(path)) as db:
        db.row_factory=sqlite3.Row
        tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        result={"schema_version":1,"generated_at":(now or datetime.now(timezone.utc)).isoformat(),
                "providers":{},"stored_field_coverage":[],"native_share_latest_run":[],
                "individual_reposts_verified":False}
        for provider in PROVIDERS:
            latest=success=None
            if TABLE in tables:
                def read_attempt(success_only=False):
                    select=f"SELECT attempted_at,status,report_json FROM {TABLE} WHERE provider=?"
                    if success_only:select+=" AND status IN ('SUCCESS','EMPTY_SAMPLE','PARTIAL_EMPTY_SAMPLE')"
                    r=db.execute(select+" ORDER BY attempted_at DESC LIMIT 1",(provider,)).fetchone()
                    if not r:return None
                    report=json.loads(r["report_json"]) if r["report_json"] else None
                    return {"at":r["attempted_at"],"status":r["status"],"sample":report}
                latest=read_attempt()
                success=read_attempt(True)
            if provider=="facebook_apify" and "facebook_collection_snapshots" in tables:
                row=db.execute("SELECT generated_at,status,rows_received,migration_keyword_matches FROM facebook_collection_snapshots ORDER BY generated_at DESC LIMIT 1").fetchone()
                if row:
                    success={"at":row["generated_at"],"status":row["status"],"sample":{"items_returned":row["rows_received"],"migration_keyword_matches":row["migration_keyword_matches"]}}
            result["providers"][provider]={"latest_attempt":latest,"last_saved_sample":success,"individual_records_ingested":False}
        if "inoreader_editorial_items_v1" in tables and "inoreader_editorial_runs_v1" in tables:
            n=db.execute("""SELECT count(*) FROM collected_posts p JOIN inoreader_editorial_items_v1 i
                ON p.source_post_id=i.source_post_id WHERE p.source='FACEBOOK'""").fetchone()[0]
            row=db.execute("SELECT completed_at,report_json FROM inoreader_editorial_runs_v1 ORDER BY completed_at DESC LIMIT 1").fetchone()
            provider=result["providers"]["inoreader"]
            provider["individual_records_ingested"]=n>0
            provider["stored_editorial_records"]=n
            provider["post_metadata"]=inoreader_metadata_summary(db)
            if row:
                report=json.loads(row["report_json"])
                fields=("inserted","updated","existing","duplicate_in_run","invalid","short","noise","operational","contact","pages","items_received","feeds_complete","feeds_pending","feeds_failed","feeds_selected","feeds_available")
                provider["live_ingestion"]={"at":row["completed_at"],**{k:report[k] for k in fields if type(report.get(k)) is int and report[k]>=0},
                    "coverage_complete":report.get("coverage_complete") is True}
                provider["facebook_metadata_field_audit"]=safe_facebook_metadata_audit(report.get("facebook_metadata_field_audit"))
        cols={r[1] for r in db.execute("PRAGMA table_info(collected_posts)")}
        required={"source","source_post_id","text","url","published_at","first_collected_at","language"}
        if not required<=cols:raise ValueError("Source schema missing")
        rows=db.execute("""SELECT upper(trim(source)) AS platform,count(*) AS records,
            sum(CASE WHEN length(trim(coalesce(source_post_id,'')))>0 THEN 1 ELSE 0 END) AS source_id_present,
            sum(CASE WHEN length(trim(coalesce(text,'')))>0 THEN 1 ELSE 0 END) AS text_present,
            sum(CASE WHEN lower(coalesce(url,'')) LIKE 'http://%' OR lower(coalesce(url,'')) LIKE 'https://%' THEN 1 ELSE 0 END) AS http_link_present,
            sum(CASE WHEN julianday(published_at) IS NOT NULL THEN 1 ELSE 0 END) AS publication_time_present,
            sum(CASE WHEN julianday(first_collected_at) IS NOT NULL THEN 1 ELSE 0 END) AS collection_time_present,
            sum(CASE WHEN lower(trim(coalesce(language,''))) NOT IN ('','unknown','und','none','null') THEN 1 ELSE 0 END) AS language_present
            FROM collected_posts GROUP BY upper(trim(source))""")
        by={r["platform"]:dict(r) for r in rows if r["platform"] in PLATFORMS}
        keys=("records","source_id_present","text_present","http_link_present","publication_time_present","collection_time_present","language_present")
        result["stored_field_coverage"]=[by.get(p,{"platform":p,**dict.fromkeys(keys,0)}) for p in PLATFORMS]
        if "native_share_run_v1" in tables:
            fields=("run_id","platform","observations","native_original","native_repost","native_quote","native_reply","native_type_unknown","forwards_known","forwards_positive","forwards_sum")
            for p in ("X","TELEGRAM"):
                row=db.execute("SELECT "+",".join(fields)+" FROM native_share_run_v1 WHERE platform=? ORDER BY run_id DESC LIMIT 1",(p,)).fetchone()
                if row:result["native_share_latest_run"].append(dict(row))
        result["native_x_post_metadata"]=summarize_x_native_posts(db)
        result["native_mastodon_post_metadata"]=mastodon_native_summary(db)
        result["native_telegram_post_metadata"]=summarize_telegram_native_posts(db)
        return result


def atomic(path,data):
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data,ensure_ascii=False,allow_nan=False,indent=2)+"\n",encoding="utf-8")
    tmp.replace(path)


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--db",type=Path,default=DB)
    sub=p.add_subparsers(dest="cmd",required=True)
    a=sub.add_parser("record")
    a.add_argument("--provider",choices=PROVIDERS,required=True)
    a.add_argument("--status",choices=STATUSES,required=True)
    a.add_argument("--run-id",required=True)
    a.add_argument("--report",type=Path)
    e=sub.add_parser("export")
    e.add_argument("--output",type=Path,required=True)
    args=p.parse_args()
    if args.cmd=="record":
        report=json.loads(args.report.read_text(encoding="utf-8")) if args.report else None
        record(args.db,args.run_id,args.provider,args.status,report)
        print("SOURCE_RECEIPT_OK",args.provider,args.status)
    else:
        report=export(args.db)
        atomic(args.output,report)
        print("NATIVE_X_POST_METADATA",json.dumps(report["native_x_post_metadata"],sort_keys=True))
        print("NATIVE_MASTODON_POST_METADATA",json.dumps(report["native_mastodon_post_metadata"],sort_keys=True))
        print("NATIVE_TELEGRAM_POST_METADATA",json.dumps(report["native_telegram_post_metadata"],sort_keys=True))
        print("SOURCE_INGESTION_HEALTH_OK")

if __name__=="__main__":
    main()



