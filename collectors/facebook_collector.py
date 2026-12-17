"""Bounded Facebook public-discourse collector: aggregate-only pilot.

No author metadata, post text, source IDs or URLs are exported. No automatic
approval of discovered groups, no database or GitHub repository writes.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
import sys
import time
import unicodedata
from datetime import datetime, timezone, timedelta
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError, URLError

ROOT = Path(__file__).resolve().parents[1]
LANGS = ("en", "ru", "ar", "fr", "es")
SEARCH_ACTOR = "lSTf18x2N28zwnbJY"
POST_ACTOR = "2chN8UQcH1CfxLRNE"
GROUP_RE = re.compile(r"[A-Za-z0-9._-]{1,150}")
TOPIC_TERMS = {
    "migration_context": ("migration", "migrant", "immigration", "asylum", "refugee", "migración", "inmigración", "refugi", "asile", "réfugi", "миграц", "мигрант", "бежен", "убежищ", "هجر", "لجوء", "لاجئ"),
    "policy_legal": ("policy", "asylum law", "visa", "citizenship", "deportation", "politique", "droit", "política", "ley", "политик", "закон", "виз", "سياسة", "قانون", "تأشيرة"),
    "humanitarian": ("humanitarian", "human rights", "shelter", "aid", "humanitaire", "derechos humanos", "humanitaria", "гуманитар", "права человека", "إنسان", "مساعد"),
    "public_discourse": ("public opinion", "debate", "discrimination", "integration", "racism", "débat", "intégration", "discriminaci", "integración", "дискусс", "интеграц", "расизм", "اندماج", "تمييز"),
    "border_security": ("border security", "border control", "coast guard", "contrôle aux frontières", "control fronterizo", "погранич", "границ", "الحدود"),
}
NOISE = ("bird migration", "animal migration", "data migration", "database migration", "migration de données", "migración de datos", "миграция данных")
SAFE_ERRORS = {"FAILED", "TIMED-OUT", "ABORTED"}

class CollectorError(RuntimeError):
    pass

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

class Apify:
    def __init__(self, token):
        if not token:
            raise CollectorError("APIFY_API_TOKEN missing")
        self.token = token
        self.opener = build_opener(NoRedirect())

    def request(self, path, payload=None):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        headers = {"Authorization": "Bearer " + self.token, "Accept": "application/json"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        request = Request("https://api.apify.com/v2/" + path, data=data,
                          headers=headers, method="POST" if data is not None else "GET")
        try:
            with self.opener.open(request, timeout=30) as resp:
                # Bound unexpected responses; never print payloads, headers or URLs.
                raw = resp.read(4 * 1024 * 1024 + 1)
                if len(raw) > 4 * 1024 * 1024:
                    raise CollectorError("API response too large")
                return json.loads(raw)
        except HTTPError as exc:
            raise CollectorError(f"Apify HTTP {exc.code}") from None
        except (URLError, TimeoutError, ValueError):
            raise CollectorError("Apify request failed; inspect run before retry") from None

    def run(self, actor_id, payload, cap, charge):
        args = urlencode({"maxTotalChargeUsd": charge, "maxItems": cap,
                          "timeout": 180, "restartOnError": "false"})
        data = self.request(f"actors/{actor_id}/runs?{args}", payload)["data"]
        run_id = resource_id(data.get("id"))
        deadline = time.monotonic() + 240
        while data.get("status") != "SUCCEEDED":
            if data.get("status") in SAFE_ERRORS:
                raise CollectorError("Actor did not finish successfully")
            if time.monotonic() >= deadline:
                raise CollectorError("Actor polling timeout; inspect Apify before retry")
            time.sleep(8)
            data = self.request("actor-runs/" + run_id)["data"]
        return resource_id(data.get("defaultDatasetId"))

    def read_rows(self, dataset, fields, limit):
        query = urlencode({"limit": limit, "fields": ",".join(fields)})
        path = f"datasets/{resource_id(dataset)}/items?{query}"
        # The dataset metadata itemCount may lag. Read items directly first,
        # retry short empty responses without starting another paid Actor.
        for attempt in range(4):
            rows = self.request(path)
            if not isinstance(rows, list) or len(rows) > limit:
                raise CollectorError("Unexpected dataset response")
            if rows or attempt == 3:
                return rows
            time.sleep(3)
        raise AssertionError("unreachable")

def resource_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9]+", value):
        raise CollectorError("Invalid resource ID")
    return value

def norm(value):
    return unicodedata.normalize("NFKC", value).casefold() if isinstance(value, str) else ""

def group_url(value):
    if not isinstance(value, str):
        raise CollectorError("Invalid approved Facebook group URL")
    try:
        p = urlsplit(value.strip())
        parts = p.path.strip("/").split("/")
        if (p.scheme != "https" or p.hostname not in ("facebook.com", "www.facebook.com", "m.facebook.com")
            or p.username or p.password or p.port or p.query or p.fragment
            or len(parts) != 2 or parts[0] != "groups" or not GROUP_RE.fullmatch(parts[1])):
            raise ValueError()
        return "https://www.facebook.com/groups/" + parts[1].casefold() + "/"
    except (ValueError, TypeError):
        raise CollectorError("Invalid approved Facebook group URL") from None

def approved_groups(env):
    raw = env.get("FACEBOOK_PUBLIC_GROUP_URLS", "").strip()
    if raw:
        try:
            values = json.loads(raw)
        except ValueError:
            raise CollectorError("FACEBOOK_PUBLIC_GROUP_URLS must be a JSON array") from None
        if not isinstance(values, list) or not 1 <= len(values) <= 3:
            raise CollectorError("Approve one to three public groups")
    else:
        values = [env.get("FACEBOOK_TEST_GROUP_URL", "")]
    urls = list(dict.fromkeys(group_url(item) for item in values))
    # Approved by operator, not inferred from search result; Actor only supports public groups.
    return urls

def chosen_keywords(config):
    lang_config = config.get("languages", {})
    selected = {}
    for lang in LANGS:
        words = lang_config.get(lang)
        if not isinstance(words, list) or not words or not isinstance(words[0], str) or not words[0].strip():
            raise CollectorError("Missing keyword configuration")
        selected[lang] = words[0]
    return selected

def discovery_summary(rows, selected):
    query_lang = {norm(q): lang for lang, q in selected.items()}
    unique = set()
    language_groups = {lang: set() for lang in LANGS}
    invalid, not_public, duplicates = 0, 0, 0
    for row in rows:
        if not isinstance(row, dict):
            invalid += 1
            continue
        try:
            url = group_url(row.get("groupUrl"))
        except CollectorError:
            invalid += 1
            continue
        # The discovery actor has been requested to apply public-only filter.
        # Labels vary by build, and unknown visibility never auto-approves.
        vals = [norm(row.get(k)) for k in ("privacy", "privacyLabel", "privacyDescription", "visibility")]
        if not any(v == "public" or v.startswith("public group") for v in vals) or any("private" in v for v in vals):
            not_public += 1
            continue
        if url in unique:
            duplicates += 1
        unique.add(url)
        lang = query_lang.get(norm(row.get("query")))
        if lang:
            language_groups[lang].add(url)
    return {"rows_received": len(rows), "unique_public_groups": len(unique),
            "duplicate_rows": duplicates, "invalid_rows": invalid,
            "nonpublic_or_unverified_rows": not_public,
            "unique_groups_by_query_language": {k: len(v) for k,v in language_groups.items()},
            "auto_approved_groups": 0}

def language_of(text):
    if len(text.strip()) < 25:
        return "unknown"
    try:
        from langdetect import detect, DetectorFactory
        DetectorFactory.seed = 0
        value = detect(text)
        return value if value in LANGS else "other"
    except Exception:
        return "unknown"

def parse_stamp(value):
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc) if dt.tzinfo else None
    except (ValueError, OverflowError):
        return None

def post_summary(rows, now=None, detect=language_of):
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=7)
    seen, language_counts, topics = set(), Counter(), Counter()
    empty = invalid = duplicate = stale = unrelated = relevant = 0
    for row in rows:
        if not isinstance(row, dict):
            invalid += 1
            continue
        identity = row.get("legacyId") or row.get("id")
        if not isinstance(identity, str) or not identity.strip() or len(identity) > 512:
            invalid += 1
            continue
        if identity in seen:
            duplicate += 1
            continue
        seen.add(identity)
        stamp = parse_stamp(row.get("time"))
        if stamp is None or stamp > now + timedelta(minutes=5):
            invalid += 1
            continue
        if stamp < cutoff:
            stale += 1
            continue
        text = row.get("text")
        if not isinstance(text, str) or not text.strip():
            empty += 1
            continue
        clean = norm(text)
        if any(term in clean for term in NOISE) or not any(term in clean for term in TOPIC_TERMS["migration_context"]):
            unrelated += 1
            continue
        relevant += 1
        lang = detect(text)
        if lang not in (*LANGS, "other", "unknown"):
            lang = "unknown"
        language_counts[lang] += 1
        for topic, terms in TOPIC_TERMS.items():
            if topic != "migration_context" and any(term in clean for term in terms):
                topics[topic] += 1
    return {"rows_received": len(rows), "duplicate_rows": duplicate, "invalid_rows": invalid,
            "older_than_7_days": stale, "empty_text_rows": empty, "unrelated_rows": unrelated,
            "migration_keyword_matches": relevant,
            "language_estimates": {k: language_counts[k] for k in (*LANGS,"other","unknown")},
            "keyword_topic_hits": {k: topics[k] for k in TOPIC_TERMS if k != "migration_context"},
            "classification_method": "multilingual_keyword_screen_v1"}

def collect(mode, api, env):
    if mode == "discover":
        selected = chosen_keywords(json.loads((ROOT / "config/facebook_keywords.json").read_text(encoding="utf-8")))
        cap = 25
        ds = api.run(SEARCH_ACTOR, {"keywords":list(selected.values()), "maxGroupsPerQuery":5,
                       "maxItems":cap,"privacy":"public","mode":"scrape"}, cap, "0.10")
        rows = api.read_rows(ds, ("groupUrl","query","privacy","privacyLabel","privacyDescription","visibility"), cap)
        return {"mode": mode, **discovery_summary(rows, selected)}
    if mode == "collect":
        groups = approved_groups(env)
        cap = len(groups) * 5
        ds = api.run(POST_ACTOR, {"startUrls":[{"url":u} for u in groups], "resultsLimit":5,
                            "viewOption":"CHRONOLOGICAL","onlyPostsNewerThan":"7 days"}, cap, "0.10")
        # No author, profile, comments, group name, URL or media fields fetched.
        # Post IDs and text exist only in process memory for dedup/topic counts.
        rows = api.read_rows(ds, ("legacyId","id","text","time"), cap)
        return {"mode":mode,"approved_groups":len(groups),**post_summary(rows)}
    raise CollectorError("Unknown mode")

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mode", choices=("discover","collect"), required=True)
    args = p.parse_args(argv)
    try:
        result = collect(args.mode, Apify(os.environ.get("APIFY_API_TOKEN","")), os.environ)
        result["schema_version"] = 1
        result["generated_at"] = datetime.now(timezone.utc).isoformat()
        result["requested_max_charge_usd"] = 0.10
        result["status"] = "OK" if result["rows_received"] else "EMPTY"
        encoded = json.dumps(result, ensure_ascii=False, indent=2)
        print(encoded)
        summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary_path:
            with open(summary_path,"a",encoding="utf-8") as f:
                f.write("### Facebook aggregate pilot\n\n```json\n"+encoded+"\n```\n")
        return 0
    except CollectorError as exc:
        print("Facebook collector: " + str(exc), file=sys.stderr)
        return 1
    except Exception:
        # Never allow tracebacks or raw payloads into public Actions logs.
        print("Facebook collector: unexpected failure; inspect Apify privately", file=sys.stderr)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())

