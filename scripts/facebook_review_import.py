"""Offline import of explicitly reviewed public issue source candidates.

The operator selects export row numbers after verifying public organization
ownership and public access, or reviewing public policy discussion metadata. No URLs need to be copied by hand. Keep raw
exports and review decisions outside the public repository.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from collectors.facebook_collector import group_url, norm, CollectorError
from collectors.facebook_reviewed_sources import TYPES, DEFAULT, load_registry

def import_reviewed(exports, decisions, previous=None, today=None):
    today = today or datetime.now(timezone.utc).date()
    if not isinstance(decisions, list):
        raise ValueError("Invalid decisions")
    # Any explicitly private access indication on the same URL blocks import.
    blocked = set()
    for rows in exports:
        if not isinstance(rows, list):
            raise ValueError("Invalid export")
        for r in rows:
            if not isinstance(r, dict):
                continue
            try:
                url = group_url(r.get("groupUrl"))
            except CollectorError:
                continue
            labels = [norm(r.get(k)) for k in ("privacy","privacyLabel","privacyDescription","visibility","visibilityDescription")]
            if any("private" in x or "only members can see" in x for x in labels):
                blocked.add(url)
    existing = {group_url(r["url"]):r for r in (previous or [])}
    for url in blocked:
        existing.pop(url,None)
    for d in decisions:
        if not isinstance(d,dict) or set(d)!={"export","row","source_type","verified_public","approved"}:
            raise ValueError("Invalid review decision")
        if (d["approved"] is not True or not isinstance(d["source_type"], str)
                or d["source_type"] not in TYPES):
            raise ValueError("Explicit public issue review required")
        if not (d["verified_public"] is True or
                (d["verified_public"] is False and d["source_type"] == "public_policy_discussion")):
            raise ValueError("Invalid public access evidence")
        if type(d["export"]) is not int or type(d["row"]) is not int:
            raise ValueError("Invalid row index")
        if not 1<=d["export"]<=len(exports) or not 1<=d["row"]<=len(exports[d["export"]-1]):
            raise ValueError("Unknown export row")
        r=exports[d["export"]-1][d["row"]-1]
        if not isinstance(r,dict):
            raise ValueError("Invalid source row")
        url=group_url(r.get("groupUrl"))
        labels=[norm(r.get(k)) for k in ("privacy","privacyLabel","privacyDescription","visibility","visibilityDescription")]
        if url in blocked or not any(x=="public" or x.startswith("public group") for x in labels):
            raise ValueError("Source access was not public in export")
        if d["verified_public"] is False and r.get("detailsStatus") != "public_details":
            raise ValueError("Export-only discussion review requires public details")
        access = "verified_public" if d["verified_public"] is True else "public_in_export"
        existing[url]={"url":url,"source_type":d["source_type"],"public_access":access,
                       "approved":True,"reviewed_on":today.isoformat()}
    if len(existing)>100:
        raise ValueError("Registry exceeds configured maximum")
    return {"schema_version":1,"sources":[existing[k] for k in sorted(existing)]}

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", type=Path, nargs="+", required=True)
    p.add_argument("--decisions", type=Path, required=True)
    p.add_argument("--previous", type=Path)
    p.add_argument("--output", type=Path, required=True)
    args=p.parse_args(argv)
    try:
        if args.output.exists():
            raise ValueError("Choose new output")
        exports=[json.loads(path.read_text(encoding="utf-8-sig")) for path in args.input]
        decisions=json.loads(args.decisions.read_text(encoding="utf-8"))
        previous=None
        if args.previous:
            load_registry(args.previous)
            previous=json.loads(args.previous.read_text(encoding="utf-8"))["sources"]
        result=import_reviewed(exports,decisions,previous)
        with args.output.open("x",encoding="utf-8") as f:
            json.dump(result,f,ensure_ascii=False,indent=2);f.write("\n")
        print("Reviewed public issue sources in registry:",len(result["sources"]))
        return 0
    except (OSError,ValueError,TypeError,KeyError,CollectorError):
        print("Review import failed; no automatic approvals",file=sys.stderr)
        return 1

if __name__=="__main__":
    raise SystemExit(main())
