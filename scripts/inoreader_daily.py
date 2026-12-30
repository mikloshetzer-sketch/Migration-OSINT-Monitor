"""Authorized public editorial folder: bounded read-only aggregate collection."""
import argparse
from datetime import datetime, timezone
from pathlib import Path
import json
import os
import re
import subprocess
import sys
from urllib.parse import quote

from inoreader_readonly_sample import (
    FOLDER, LIMIT, ProbeError, request_json, summarize, body_text, topic_sample, write_summary
)

MAX_FEEDS = 15


def choose_daily_feeds(data, now):
    """Folder membership is the user's source review; never discover other feeds."""
    subscriptions = data.get("subscriptions")
    if not isinstance(subscriptions, list):
        raise ProbeError("INVALID_SUBSCRIPTIONS")
    selected = [s for s in subscriptions if isinstance(s, dict)
        and isinstance(s.get("categories"), list)
        and any(isinstance(c, dict) and c.get("label") == FOLDER for c in s["categories"])]
    ids = set()
    for item in selected:
        ident = item.get("id")
        if item.get("feedType") != "facebook" or not isinstance(ident, str) or not ident.startswith("feed/") or len(ident)>2048:
            raise ProbeError("UNSUPPORTED_FOLDER_SOURCE")
        ids.add(ident)
    if not ids:
        raise ProbeError("EMPTY_APPROVED_FOLDER")
    ordered = sorted(ids)
    # A rotating window bounds requests without permanently excluding new feeds.
    start = ((now.date().toordinal()*2 + now.hour//12)*MAX_FEEDS) % len(ordered)
    batch = [ordered[(start+i)%len(ordered)] for i in range(min(MAX_FEEDS,len(ordered)))]
    return batch, len(ordered)


def token_refresh(request, client_id, secret, old, persist):
    response = request("/oauth2/token",stage="OAUTH_REFRESH",form={
        "client_id":client_id,"client_secret":secret,"grant_type":"refresh_token","refresh_token":old})
    access=response.get("access_token")
    new=response.get("refresh_token")
    if response.get("scope")!="read" or not isinstance(access,str) or not access or not isinstance(new,str) or not new or len(new)>4096:
        raise ProbeError("INVALID_READ_ONLY_TOKEN_RESPONSE")
    if new!=old:
        # Persist a rotated refresh token BEFORE using the new access token.
        persist(new)
    return access


class GitHubSecretRotator:
    def __init__(self, repo, pat):
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+",repo or "") or not pat:
            raise ProbeError("ROTATION_NOT_CONFIGURED")
        self.repo=repo
        self.env={"PATH":os.environ.get("PATH",""),"HOME":os.environ.get("HOME",""),"GH_TOKEN":pat}
    def call(self,args,value=None):
        try:
            subprocess.run(["gh","secret",*args,"--repo",self.repo],env=self.env,
                input=value,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=30,check=True)
        except (OSError,subprocess.SubprocessError):
            raise ProbeError("SECRET_ROTATION_FAILED_REAUTHORIZE_IF_NEEDED") from None
    def preflight(self):
        self.call(["list","--app","actions"])
    def persist(self,value):
        self.call(["set","INOREADER_REFRESH_TOKEN","--app","actions"],value.encode())


def arabic_script_sample(text):
    # Script estimate only; Arabic, Persian, Urdu, etc. can share this script.
    letters=[c for c in text if c.isalpha()]
    arabic=sum(0x0600<=ord(c)<=0x06ff or 0x0750<=ord(c)<=0x077f or 0x08a0<=ord(c)<=0x08ff for c in letters)
    return len(letters)>=30 and arabic>=20 and arabic/len(letters)>=0.4


def collect(access, now, request=request_json):
    batch, total_sources=choose_daily_feeds(request("/reader/api/0/subscription/list",token=access,stage="SUBSCRIPTIONS"),now)
    reports=[]; texts=[]
    for number,feed in enumerate(batch,1):
        response=request("/reader/api/0/stream/contents/"+quote(feed,safe="")+"?n="+str(LIMIT),token=access,stage="STREAM_"+str(number))
        reports.append(summarize(response))
        texts.extend(body_text(x) for x in response["items"] if isinstance(x,dict))
    with_records=sum(r["items_returned"]>0 for r in reports)
    status="OK" if with_records==len(reports) else "EMPTY_SAMPLE" if with_records==0 else "PARTIAL_EMPTY_SAMPLE"
    out={"status":status,"sources_tested":len(reports),"sources_available":total_sources,
         "sample_limit_per_source":LIMIT,"sample_limit_total":len(reports)*LIMIT,
         "sources_with_records":with_records,"sources_with_text":sum(r["nonempty_summary_text"]>0 for r in reports),
         "arabic_script_sample_texts":sum(arabic_script_sample(t) for t in texts)}
    for key in ("items_returned","invalid_items","nonempty_summary_text","summary_at_least_100_chars","nonempty_title",
                "published_field_present","ingestion_timestamp_present","canonical_http_link_present"):
        out[key]=sum(r[key] for r in reports)
    out.update(source_field_coverage=[{"sample_number":i,**r} for i,r in enumerate(reports,1)],
               content_saved=False,credentials_saved=False,provider="inoreader",platform="facebook",
               schema_version=2,sampled_at=now.isoformat(),public_policy_topic_sample=topic_sample(texts))
    return out


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--output",type=Path,required=True)
    args=p.parse_args()
    client=os.environ.pop("INOREADER_CLIENT_ID","").strip()
    secret=os.environ.pop("INOREADER_CLIENT_SECRET","").strip()
    refresh=os.environ.pop("INOREADER_REFRESH_TOKEN","").strip()
    pat=os.environ.pop("INOREADER_SECRET_ROTATOR","").strip()
    if not all((client,secret,refresh,pat)):
        print("INOREADER_NOT_CONFIGURED: four required secrets missing or incomplete; no API request")
        return 2
    rotator=GitHubSecretRotator(os.environ.get("GITHUB_REPOSITORY"),pat)
    rotator.preflight()
    access=token_refresh(request_json,client,secret,refresh,rotator.persist)
    total=collect(access,datetime.now(timezone.utc))
    write_summary(total,args.output)
    print("INOREADER_DAILY_OK",total["status"],"feeds",total["sources_tested"],"available",total["sources_available"],"records",total["items_returned"])
    return 0


if __name__=="__main__":
    try:
        sys.exit(main())
    except ProbeError as e:
        print("INOREADER_DAILY_FAILED:",e)
        sys.exit(1)
    except Exception:
        print("INOREADER_DAILY_FAILED: unexpected error; no API response printed")
        sys.exit(1)
