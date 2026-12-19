"""Bounded Facebook public-discourse collector: aggregate-only pilot.

No author metadata, post text, source IDs or URLs are exported. No automatic
approval of discovered groups, no database or GitHub repository writes.
Version 2.3: shared migration lexicon and a portable aggregate report.
Optional source quality diagnostics use run-local batch positions only.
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
QUERY_SETS = ("policy", "asylum")
COLLECTOR_VERSION = "2.3"
CLASSIFICATION_METHOD = "shared_migration_lexicon_v2"
SEARCH_ACTOR = "lSTf18x2N28zwnbJY"
POST_ACTOR = "2chN8UQcH1CfxLRNE"
GROUP_RE = re.compile(r"[A-Za-z0-9._-]{1,150}")
TOPIC_TERMS = {
    "policy_legal": ("policy", "asylum law", "visa", "citizenship", "deportation", "politique", "droit", "política", "ley", "политик", "закон", "виз", "سياسة", "قانون", "تأشيرة"),
    "humanitarian": ("humanitarian", "human rights", "shelter", "aid", "humanitaire", "derechos humanos", "humanitaria", "гуманитар", "права человека", "إنسان", "مساعد"),
    "public_discourse": ("public opinion", "debate", "discrimination", "integration", "racism", "débat", "intégration", "discriminaci", "integración", "дискусс", "интеграц", "расизм", "اندماج", "تمييز"),
    "border_security": ("border security", "border control", "coast guard", "contrôle aux frontières", "control fronterizo", "погранич", "границ", "الحدود"),
}
NOISE = ("bird migration", "animal migration", "data migration", "database migration", "migration de données", "migración de datos", "миграция данных",
         "migrazione dei dati", "migração de dados", "data migratie", "adatmigráció",
         "madárvonulás", "migración de aves", "migration des oiseaux", "vogelflug",
         "هجرة الطيور", "ترحيل البيانات", "миграция птиц")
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

def lexical_norm(value):
    return norm(value).replace("’", "'")

def compile_terms(values, plural=False):
    terms = sorted({lexical_norm(x).strip() for x in values if isinstance(x,str) and x.strip()},
                   key=lambda x: (-len(x), x))
    if not terms:
        raise CollectorError("Missing common vocabulary")
    parts = []
    for term in terms:
        # Spaces and apostrophes are normalized, and whole-token boundaries
        # prevent unrelated substring matches (for example bird migration noise).
        suffix = r"(?:s|es)?" if plural and re.fullmatch(r"[a-zà-öø-ÿ ]{4,}",term) and not term.endswith("s") else ""
        parts.append(re.escape(term) + suffix)
    return re.compile(r"(?<!\w)(?:" + "|".join(parts) + r")(?!\w)")

def load_shared_lexicon(path=None):
    """Use shared human-migration vocabulary, not locations or movement terms."""
    try:
        raw = json.loads(Path(path or ROOT / "config/keywords.json").read_text(encoding="utf-8"))
        langs = raw["migration_by_language"]
        policy = raw["operational"]["POLICY"]
        if (raw.get("version") != "2.0" or not isinstance(langs,dict)
            or len(langs) < 21 or not set(LANGS) <= langs.keys()
            or any(not isinstance(terms,list) or not terms or
                   any(not isinstance(t,str) or not t.strip() for t in terms)
                   for terms in langs.values())
            or not isinstance(policy,list) or not policy or
            any(not isinstance(t,str) or not t.strip() for t in policy)):
            raise ValueError()
        # The existing topic buckets stay stable; shared POLICY adds
        # general public-policy vocabulary, not location/operational tracking.
        explicit_policy = {"migration policy", "asylum policy", "política migratoria",
                           "politique migratoire", "politica migratoria", "سياسة الهجرة",
                           "migrációs politika", "menekültügyi szabályozás"}
        patterns = [compile_terms(terms, plural=lang in ("en","fr","es"))
                    for lang,terms in langs.items()]
        specific = [t for t in policy if lexical_norm(t) in explicit_policy]
        if specific:
            patterns.append(compile_terms(specific))
        return patterns, compile_terms(policy)
    except (OSError,ValueError,TypeError,KeyError,AttributeError) as exc:
        raise CollectorError("Invalid or missing common keyword configuration") from None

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

def chosen_keywords(config, query_set="policy"):
    if query_set not in QUERY_SETS:
        raise CollectorError("Unknown query set")
    index = QUERY_SETS.index(query_set)
    lang_config = config.get("languages", {})
    selected = {}
    for lang in LANGS:
        words = lang_config.get(lang)
        if (not isinstance(words, list) or len(words) <= index
            or not isinstance(words[index], str) or not words[index].strip()):
            raise CollectorError("Missing keyword configuration")
        selected[lang] = words[index].strip()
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
        vals = [norm(row.get(k)) for k in ("privacy", "privacyLabel", "privacyDescription", "visibility", "visibilityDescription")]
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

QUALITY_COUNTERS = ("rows_received", "duplicate_rows", "invalid_rows", "older_than_7_days",
                    "empty_text_rows", "unrelated_rows", "migration_keyword_matches")

def batch_position(row, groups):
    """Match only canonical URLs from the approved run input; never guess."""
    if not isinstance(row, dict):
        return 0
    matches = set()
    for field in ("inputUrl", "facebookUrl"):
        try:
            url = group_url(row.get(field))
        except CollectorError:
            continue
        if url in groups:
            matches.add(groups.index(url) + 1)
    return next(iter(matches)) if len(matches) == 1 else 0

def quality_bucket(counter):
    counts = {k: counter[k] for k in QUALITY_COUNTERS}
    n = counts["rows_received"]
    relevant = counts["migration_keyword_matches"]
    usable = counts["unrelated_rows"] + relevant
    return {**counts, "usable_text_rows": usable,
            "text_coverage_percent": round(100 * usable / n, 1) if n else None,
            "migration_match_percent_of_usable_text": round(100 * relevant / usable, 1) if usable else None}

def post_summary(rows, now=None, detect=language_of, groups=None, lexicon=None):
    migration_patterns, policy_pattern = lexicon if lexicon is not None else load_shared_lexicon()
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=7)
    seen, language_counts, topics = set(), Counter(), Counter()
    empty = invalid = duplicate = stale = unrelated = relevant = 0
    # Position zero is explicitly unassigned; no source URL is retained.
    buckets = [Counter() for _ in range(len(groups or []) + 1)] if groups is not None else None
    for row in rows:
        bucket = buckets[batch_position(row, groups)] if buckets is not None else Counter()
        bucket["rows_received"] += 1
        if not isinstance(row, dict):
            invalid += 1
            bucket["invalid_rows"] += 1
            continue
        identity = row.get("legacyId") or row.get("id")
        if not isinstance(identity, str) or not identity.strip() or len(identity) > 512:
            invalid += 1
            bucket["invalid_rows"] += 1
            continue
        if identity in seen:
            duplicate += 1
            bucket["duplicate_rows"] += 1
            continue
        seen.add(identity)
        stamp = parse_stamp(row.get("time"))
        if stamp is None or stamp > now + timedelta(minutes=5):
            invalid += 1
            bucket["invalid_rows"] += 1
            continue
        if stamp < cutoff:
            stale += 1
            bucket["older_than_7_days"] += 1
            continue
        text = row.get("text")
        if not isinstance(text, str) or not text.strip():
            empty += 1
            bucket["empty_text_rows"] += 1
            continue
        clean = lexical_norm(text)
        if any(term in clean for term in NOISE) or not any(p.search(clean) for p in migration_patterns):
            unrelated += 1
            bucket["unrelated_rows"] += 1
            continue
        relevant += 1
        bucket["migration_keyword_matches"] += 1
        lang = detect(text)
        if lang not in (*LANGS, "other", "unknown"):
            lang = "unknown"
        language_counts[lang] += 1
        for topic, terms in TOPIC_TERMS.items():
            if any(term in clean for term in terms) or (topic == "policy_legal" and policy_pattern.search(clean)):
                topics[topic] += 1
    usable = unrelated + relevant
    result = {"rows_received": len(rows), "duplicate_rows": duplicate, "invalid_rows": invalid,
            "usable_text_rows":usable,
            "text_coverage_percent":round(100*usable/len(rows),1) if rows else None,
            "migration_match_percent_of_usable_text":round(100*relevant/usable,1) if usable else None,
            "source_quality_status":("NO_ROWS" if not rows else "NO_RELEVANT_TEXT" if not relevant else "SMALL_SAMPLE" if len(rows)<20 else "SCREENED"),
            "older_than_7_days": stale, "empty_text_rows": empty, "unrelated_rows": unrelated,
            "migration_keyword_matches": relevant,
            "language_estimates": {k: language_counts[k] for k in (*LANGS,"other","unknown")},
            "keyword_topic_hits": {k: topics[k] for k in TOPIC_TERMS},
            "classification_method": CLASSIFICATION_METHOD}
    if buckets is not None:
        result["source_quality_diagnostic"] = {
            "schema_version": 1,
            "scope": "run_local_input_order",
            "matched_rows": sum(b["rows_received"] for b in buckets[1:]),
            "by_batch_position": [
                {"batch_position": i, **quality_bucket(b)}
                for i, b in enumerate(buckets[1:], 1)
            ],
            "unassigned": quality_bucket(buckets[0]),
        }
    return result

def collect(mode, api, env, language="en", query_set="policy"):
    if mode == "discover":
        selected = chosen_keywords(json.loads((ROOT / "config/facebook_keywords.json").read_text(encoding="utf-8")), query_set)
        if language != "all" and language not in LANGS:
            raise CollectorError("Unknown discovery language")
        selected = {k:v for k,v in selected.items() if language == "all" or k == language}
        charge = "0.02" if language == "all" else "0.10"
        results, all_rows = {}, []
        for lang, keyword in selected.items():
            try:
                ds = api.run(SEARCH_ACTOR, {"keywords":[keyword], "maxGroupsPerQuery":5,
                               "maxItems":5,"privacy":"public","mode":"scrape"}, 5, charge)
                rows = api.read_rows(ds, ("groupUrl","query","privacy","privacyLabel","privacyDescription","visibility","visibilityDescription"), 5)
                # Isolated Actor input proves query context even if the build omits query.
                tagged = [dict(row, query=keyword) if isinstance(row, dict) else row for row in rows]
                individual = discovery_summary(tagged, {lang:keyword})
                results[lang] = {
                    "status": "OK" if rows else "EMPTY",
                    "rows_received": len(rows),
                    "unique_public_groups": individual["unique_public_groups"],
                    "requested_max_charge_usd": float(charge),
                }
                all_rows.extend(tagged)
            except CollectorError as exc:
                # A POST may already have started a paid run; never retry the Actor.
                results[lang] = {"status":"FAILED_OR_UNCERTAIN",
                                 "requested_max_charge_usd":float(charge)}
                # Stop the batch if a failed/uncertain run may still be active.
                break
        for lang in selected:
            if lang not in results:
                results[lang] = {"status":"NOT_RUN"}
        return {"mode":mode, "language_selection":language, "query_set":query_set, "per_language_runs":results,
                "requested_max_charge_usd":0.10,
                **discovery_summary(all_rows, selected)}
    if mode == "collect":
        groups = approved_groups(env)
        lexicon = load_shared_lexicon()  # Validate before starting a paid Actor.
        posts_per_group = 10 if len(groups) == 1 else 5
        cap = len(groups) * posts_per_group
        ds = api.run(POST_ACTOR, {"startUrls":[{"url":u} for u in groups], "resultsLimit":posts_per_group,
                            "viewOption":"CHRONOLOGICAL","onlyPostsNewerThan":"7 days"}, cap, "0.10")
        # No author, profile, comments, group name, post URL or media fields fetched.
        # Group input metadata is used only for aggregate quality attribution.
        # Post IDs, text and group URLs remain in process memory, never exported.
        rows = api.read_rows(ds, ("legacyId","id","text","time","inputUrl","facebookUrl"), cap)
        return {"mode":mode,"approved_groups":len(groups),"posts_per_group_requested":posts_per_group,**post_summary(rows, groups=groups, lexicon=lexicon)}
    raise CollectorError("Unknown mode")

def report_metadata(result, now=None):
    """Add a portable aggregate contract; no source or post identifiers."""
    result = dict(result)
    result["schema_version"] = 1  # Preserve existing aggregate schema compatibility.
    result["collector_version"] = COLLECTOR_VERSION
    result["platform"] = "facebook"
    result["generated_at"] = (now or datetime.now(timezone.utc)).isoformat()
    result["requested_max_charge_usd"] = 0.10
    result["aggregation_scope"] = "bounded_sample"
    result["representative_sample"] = False
    result["sample_window_days"] = 7 if result["mode"] == "collect" else None
    failed = any(r.get("status") in ("FAILED_OR_UNCERTAIN","NOT_RUN")
                 for r in result.get("per_language_runs", {}).values())
    result["status"] = "PARTIAL_OR_FAILED" if failed else "OK" if result["rows_received"] else "EMPTY"
    return result

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mode", choices=("discover","collect"), required=True)
    p.add_argument("--language", choices=(*LANGS,"all"), default="en")
    p.add_argument("--query-set", choices=QUERY_SETS, default="policy")
    p.add_argument("--output", type=Path, help="Optional aggregate JSON file; never raw records")
    args = p.parse_args(argv)
    try:
        if args.output and (args.output.exists() or not args.output.parent.is_dir()):
            raise CollectorError("Output must be a new file in an existing directory")
        result = report_metadata(collect(args.mode, Apify(os.environ.get("APIFY_API_TOKEN","")),
                                         os.environ, args.language, args.query_set))
        encoded = json.dumps(result, ensure_ascii=False, indent=2)
        if args.output:
            # Refuse to overwrite any existing file.
            with args.output.open("x", encoding="utf-8") as f:
                f.write(encoded + "\n")
        print(encoded)
        summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary_path:
            with open(summary_path,"a",encoding="utf-8") as f:
                f.write("### Facebook aggregate collector 2.3\n\n```json\n"+encoded+"\n```\n")
        return 1 if result["status"] == "PARTIAL_OR_FAILED" else 0
    except CollectorError as exc:
        print("Facebook collector: " + str(exc), file=sys.stderr)
        return 1
    except Exception:
        # Never allow tracebacks or raw payloads into public Actions logs.
        print("Facebook collector: unexpected failure; inspect Apify privately", file=sys.stderr)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())




