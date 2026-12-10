"""
Migration OSINT Monitor
Bot & Coordination Analysis V11.0

Read-only coordination signal detection.
Coordination signals do not constitute proof of bot activity.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import unicodedata

from collections import Counter, defaultdict, deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from itertools import combinations


# ==========================================================
# PATHS AND SETTINGS
# ==========================================================

ROOT = Path(__file__).resolve().parents[1]

DEFAULT_DB = (
    ROOT / "database" / "migration_osint_monitor.db"
)

DEFAULT_OUTPUT = ROOT / "bot-coordination.json"

URL_RE = re.compile(r"https?://\S+", re.I)
SPACE_RE = re.compile(r"\s+")


# ==========================================================
# TIMESTAMP NORMALIZATION
# ==========================================================

def as_utc(value):

    if not value:
        return None

    try:
        date = datetime.fromisoformat(
            str(value).strip().replace("Z", "+00:00")
        )

        if date.tzinfo is None:
            return date.replace(tzinfo=timezone.utc)

        return date.astimezone(timezone.utc)

    except (ValueError, TypeError):
        return None


# ==========================================================
# TEXT NORMALIZATION
# ==========================================================

def normalize(text):

    text = unicodedata.normalize(
        "NFKC", str(text or "")
    ).casefold()

    text = URL_RE.sub(" ", text)

    text = re.sub(
        r"[^\w\s]",
        " ",
        text,
        flags=re.UNICODE
    )

    return SPACE_RE.sub(" ", text).strip()


# ==========================================================
# AUTHOR IDENTIFICATION
# ==========================================================

def author_key(row):

    source = str(
        row.get("source") or ""
    ).strip().casefold()

    author = str(
        row.get("author") or ""
    ).strip().casefold()

    invalid_authors = {
        "unknown",
        "none",
        "n/a",
        "[deleted]",
        "[removed]",
        "-"
    }

    if not source or not author:
        return None

    if author in invalid_authors:
        return None

    # Identical usernames on different platforms
    # are not treated as the same person.

    return source, author


# ==========================================================
# DATABASE READER
# ==========================================================

def load_posts(db_path: Path, days: int = 30, as_of=None):

    if not db_path.is_file():
        raise FileNotFoundError(
            f"Database missing: {db_path}"
        )

    uri = f"{db_path.resolve().as_uri()}?mode=ro"

    connection = sqlite3.connect(uri, uri=True)

    try:
        connection.row_factory = sqlite3.Row

        columns = {
            row[1]
            for row in connection.execute(
                "PRAGMA table_info(collected_posts)"
            )
        }

        required = {
            "source",
            "source_post_id",
            "author",
            "text",
            "published_at",
            "url"
        }

        if not required.issubset(columns):
            raise ValueError(
                f"Missing columns: {sorted(required - columns)}"
            )

        rows = [
            dict(row)
            for row in connection.execute(
                """
                SELECT
                    source,
                    source_post_id,
                    author,
                    text,
                    published_at,
                    url
                FROM collected_posts
                """
            )
        ]

    finally:
        connection.close()

    valid_dates = [
        as_utc(row.get("published_at"))
        for row in rows
    ]

    reference = as_of or max(
        (
            date for date in valid_dates
            if date is not None
        ),
        default=datetime.now(timezone.utc)
    )

    cutoff = reference - timedelta(days=days)

    filtered = []

    for row in rows:

        date = as_utc(row.get("published_at"))

        if date and cutoff <= date <= reference:

            row["_date"] = date

            filtered.append(row)

    return filtered, reference


# ==========================================================
# COORDINATION ANALYSIS
# ==========================================================

def similar_text_signals(prepared, window, threshold=0.85):
    """Exact Jaccard similarity of character trigrams; distinct authors.

    Inverted index limits comparisons to active posts sharing a trigram.
    Counts post pairs, not events or confirmed bots.
    """
    if not 0 < threshold <= 1:
        raise ValueError("Similarity threshold must be in (0, 1]")
    active = deque()
    index = defaultdict(set)
    records = {}
    counts = Counter()
    daily = Counter()
    total = cross = comparisons = 0
    for i, item in enumerate(sorted(prepared, key=lambda x: x['time'])):
        while active and item['time'] - records[active[0]][0]['time'] > window:
            old = active.popleft()
            _, grams = records.pop(old)
            for gram in grams:
                index[gram].discard(old)
                if not index[gram]:
                    del index[gram]
        text = item['norm']
        grams = {text[j:j+3] for j in range(len(text)-2)}
        if not grams:
            continue
        overlaps = Counter()
        for gram in grams:
            overlaps.update(index.get(gram, ()))
        for other_id, overlap in overlaps.items():
            other, other_grams = records[other_id]
            if item['author'] == other['author'] or item['hash'] == other['hash']:
                continue
            comparisons += 1
            similarity = overlap / (len(grams) + len(other_grams) - overlap)
            if similarity < threshold:
                continue
            total += 1
            platforms = {item['author'][0], other['author'][0]}
            cross += len(platforms) > 1
            counts.update(p.upper() for p in platforms)
            daily[item['time'].date().isoformat()] += 1
        records[i] = (item, grams)
        active.append(i)
        for gram in grams:
            index[gram].add(i)
    return {
        'method': 'Character trigram set Jaccard similarity; nonidentical normalized texts, distinct platform-scoped authors, within the configured time window.',
        'threshold': threshold,
        'minimum_distinct_authors': 2,
        'matching_post_pairs': total,
        'cross_platform_post_pairs': cross,
        'candidate_comparisons': comparisons,
        'platform_pair_counts': dict(sorted(counts.items())),
        'daily_pair_counts': dict(sorted(daily.items())),
        'limitations': ['Pairs are not unique events or bots.', 'Shared news and quotations may match.', 'Not semantic or multilingual paraphrase detection.', 'No author identifiers exported.'],
    }


def advanced_analysis(rows, prepared, window, pair_contents, similarity_threshold):
    """Independent indicators; no identity attribution or bot probability."""
    from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
    from statistics import median
    links = defaultdict(list)
    activity = defaultdict(list)
    edges = defaultdict(lambda: {'exact': set(), 'urls': set(), 'lags': [], 'first': Counter()})
    raw_count = rejected_count = own_count = 0
    for row in rows:
        a = author_key(row)
        t = row.get('_date') or as_utc(row.get('published_at'))
        if not a or not t:
            continue
        activity[a].append(t)
        own = canonical_url(row.get('url'))
        urls, raw, rejected = extract_embedded_urls(row.get('text'))
        raw_count += raw
        rejected_count += rejected
        own_count += int(own in urls)
        for link in urls - {own}:
            links[link].append((t,a))
    domains = Counter()
    url_events = cross = 0
    daily = Counter()
    for link, items in links.items():
        items.sort()
        left = 0
        while left < len(items):
            end = left + 1
            while end < len(items) and items[end][0]-items[left][0] <= window:
                end += 1
            first = {}
            for t,a in items[left:end]:
                first.setdefault(a,t)
            if len(first)<2:
                left += 1
                continue
            url_events += 1
            cross += len({a[0] for a in first})>1
            domains[urlsplit(link).hostname] += 1
            daily[items[left][0].date().isoformat()] += 1
            for a,b in combinations(sorted(first),2):
                e = edges[a,b]
                e['urls'].add(link)
                e['lags'].append(abs((first[a]-first[b]).total_seconds()))
                if first[a]!=first[b]:
                    e['first'][a if first[a]<first[b] else b]+=1
            left = end
    for pair, hashes in pair_contents.items():
        edges[pair]['exact'].update(hashes)
    # Reconstruct exact-text timing independently, using the same time bound.
    by_hash = defaultdict(list)
    for item in prepared:
        by_hash[item['hash']].append(item)
    for h, items in by_hash.items():
        items.sort(key=lambda x:x['time'])
        for i, a in enumerate(items):
            for j in range(i+1,len(items)):
                b=items[j]
                lag=(b['time']-a['time']).total_seconds()
                if lag>window.total_seconds(): break
                pair=tuple(sorted((a['author'],b['author'])))
                if pair[0]==pair[1] or h not in pair_contents.get(pair,()): continue
                e=edges[pair]
                e['lags'].append(lag)
                if lag: e['first'][a['author']]+=1
    # Export only aggregate component sizes and anonymous edge patterns.
    graph=defaultdict(set)
    patterns=[]
    for (a,b),e in edges.items():
        n,m=len(e['exact']),len(e['urls'])
        if n<2 and m<2 and not (n and m): continue
        graph[a].add(b); graph[b].add(a)
        lag=median(e['lags']) if e['lags'] else None
        score=min(100, min(40,10*n)+min(40,10*m)+(10 if n and m else 0)+(10 if lag is not None and lag<=300 else 0))
        patterns.append({'platforms':sorted({a[0],b[0]}),'distinct_exact_texts':n,'distinct_shared_urls':m,'median_lag_seconds':lag,'timing_observations':len(e['lags']),'leading_share':round(max(e['first'].values())/sum(e['first'].values()),3) if e['first'] else None,'priority_score':score})
    patterns.sort(key=lambda x:(-x['priority_score'],-x['distinct_exact_texts'],-x['distinct_shared_urls'],x['platforms']))
    seen=set(); sizes=[]
    for node in graph:
        if node in seen: continue
        stack=[node]; seen.add(node); size=0
        while stack:
            cur=stack.pop(); size+=1
            for nxt in graph[cur]-seen:
                seen.add(nxt); stack.append(nxt)
        sizes.append(size)
    frequencies=defaultdict(list)
    for a,times in activity.items():
        frequencies[a[0]].append(len(times))
    return {'url_coordination':{'url_validation': {'version':'7.1','raw_url_occurrences':raw_count,'accepted_url_occurrences':raw_count-rejected_count,'rejected_url_occurrences':rejected_count,'own_url_exclusions':own_count,'rejection_rate_percent':round(100*rejected_count/raw_count,2) if raw_count else 0},'distinct_embedded_urls':len(links),'shared_url_windows':url_events,'cross_platform_windows':cross,'top_domains':dict(domains.most_common(30)),'daily_windows':dict(sorted(daily.items())),'method':'Embedded HTTP URLs only; tracking parameters removed; short links not resolved; minimum two authors.'},'temporal_activity':{'platforms':{p:{'authors':len(v),'median_collected_posts_per_author':median(v),'max_collected_posts_per_author':max(v)} for p,v in sorted(frequencies.items())},'method':'Observed sample counts, not full account activity.'},'priority_network':{'edge_count':len(patterns),'node_count':len(graph),'component_count':len(sizes),'component_sizes':sorted(sizes,reverse=True),'top_patterns':patterns[:100],'score_method':'10 per distinct exact text and URL, capped at 40 each; 10 for both types; 10 for median lag <=300 seconds. Heuristic, not calibrated; correlated indicators possible. Similar-text matches remain separate.','limitations':['Shared news sources may produce matches.','Timing observations can repeat across text and URL indicators.','No author identifiers or graph adjacency exported.','URL extraction limited to stored text; no redirect resolution.']}}


def analyze(
    rows,
    window_minutes=60,
    min_chars=45,
    min_authors=3,
    sample_limit=5,
    reference=None,
    similarity_threshold=0.85
):

    if (
        window_minutes < 1
        or min_authors < 2
        or min_chars < 1
    ):
        raise ValueError("Invalid analysis thresholds")

    prepared = []

    excluded = Counter()

    for row in rows:

        timestamp = (
            row.get("_date")
            or as_utc(row.get("published_at"))
        )

        author = author_key(row)

        content = normalize(row.get("text"))

        if not timestamp:
            excluded["missing_timestamp"] += 1
            continue

        if not author:
            excluded["missing_author"] += 1
            continue

        if len(content) < min_chars:
            excluded["short_text"] += 1
            continue

        prepared.append({
            "row": row,
            "time": timestamp,
            "author": author,
            "norm": content,
            "hash": hashlib.sha256(
                content.encode("utf-8")
            ).hexdigest()
        })

    # Group identical normalized texts.

    groups = defaultdict(list)

    for item in prepared:
        groups[item["hash"]].append(item)

    events = []
    pair_contents = defaultdict(set)
    pair_events = Counter()

    window = timedelta(minutes=window_minutes)

    for key, items in groups.items():

        items.sort(key=lambda item: item["time"])

        if len({
            item["author"] for item in items
        }) < min_authors:
            continue

        left = 0

        while left < len(items):

            start = items[left]

            end = left

            while (
                end < len(items)
                and items[end]["time"] - start["time"] <= window
            ):
                end += 1

            candidates = items[left:end]

            authors = {
                item["author"]
                for item in candidates
            }

            if len(authors) < min_authors:
                left += 1
                continue

            platforms = sorted({
                author[0]
                for author in authors
            })

            for pair in combinations(sorted(authors), 2):
                pair_contents[pair].add(key)
                pair_events[pair] += 1

            events.append({

                "indicator":
                    "IDENTICAL_TEXT_MULTI_AUTHOR_WINDOW",

                "text_hash": key[:20],

                "start_at":
                    candidates[0]["time"].isoformat(),

                "end_at":
                    candidates[-1]["time"].isoformat(),

                "post_count": len(candidates),

                "distinct_authors": len(authors),

                "platforms": platforms,

                "cross_platform": len(platforms) > 1,

                "evidence": [

                    {
                        "source":
                            item["row"].get("source"),

                        "url":
                            item["row"].get("url"),

                        "published_at":
                            item["time"].isoformat()
                    }

                    for item in candidates[:sample_limit]

                ]

            })

            # Prevent overlapping windows from inflating
            # the number of detected signals.

            left = end

    events.sort(
        key=lambda event: (
            -event["distinct_authors"],
            -event["post_count"],
            event["start_at"]
        )
    )

    platform_counts = Counter(
        str(row.get("source") or "UNKNOWN")
        for row in rows
    )

    analyzed_platform_counts = Counter(
        item["author"][0].upper()
        for item in prepared
    )

    signal_platform_counts = Counter()

    daily_signals = Counter()

    for event in events:

        for platform in event["platforms"]:

            signal_platform_counts[
                platform.upper()
            ] += 1

        daily_signals[
            event["start_at"][:10]
        ] += 1

    recurring = []
    for pair, hashes in pair_contents.items():
        if len(hashes) < 2:
            continue
        recurring.append({
            "platforms": sorted({a[0] for a in pair}),
            "distinct_contents": len(hashes),
            "shared_events": pair_events[pair],
            "cross_platform": pair[0][0] != pair[1][0],
        })
    recurring.sort(key=lambda x: (-x["distinct_contents"], -x["shared_events"], x["platforms"]))

    return {

        "schema_version": "1.0",
        "analysis_version": "11.0",
        **advanced_analysis(rows, prepared, window, pair_contents, similarity_threshold),
        "similar_text_coordination": similar_text_signals(prepared, window, similarity_threshold),
        "recurring_coordination": {
            "minimum_distinct_contents": 2,
            "pair_count": len(recurring),
            "cross_platform_pair_count": sum(x["cross_platform"] for x in recurring),
            "pair_distribution": dict(sorted(Counter(x["distinct_contents"] for x in recurring).items())),
            "top_pair_patterns": recurring[:100],
            "exported_pair_patterns": min(len(recurring), 100),
            "method": "Distinct normalized texts shared in detected windows by the same platform-scoped author pair; identifiers omitted.",
        },

        "generated_at":
            datetime.now(timezone.utc).isoformat(),

        "reference_at":
            reference.isoformat() if reference else None,

        "status":
            "SIGNALS_ONLY_NOT_BOT_PROOF",

        "method": (
            "Identical normalized text among "
            f"at least {min_authors} distinct authors "
            f"within a {window_minutes}-minute window."
        ),

        "parameters": {
            "window_minutes": window_minutes,
            "min_chars": min_chars,
            "min_authors": min_authors
        },

        "total_posts": len(rows),

        "analyzed_posts": len(prepared),

        "excluded_posts": dict(excluded),

        "distinct_authors": len({
            item["author"]
            for item in prepared
        }),

        "coordination_signal_groups": len(events),

        "cross_platform_signals": sum(
            event["cross_platform"]
            for event in events
        ),

        "platform_counts":
            dict(sorted(platform_counts.items())),

        "analyzed_platform_counts":
            dict(sorted(analyzed_platform_counts.items())),

        "signal_platform_counts":
            dict(sorted(signal_platform_counts.items())),

        "daily_signals": [

            {
                "date": date,
                "count": count
            }

            for date, count in sorted(
                daily_signals.items()
            )

        ],

        "limitations": [

            "Identical content can result from legitimate "
            "news syndication, quotation or advocacy.",

            "No profile-level bot probability or attribution.",

            "No cross-platform identity matching.",

            "Posts without author, timestamp or sufficient "
            "text are excluded.",

            "The analysis covers collected posts only, "
            "not the entire platform.",

            "Telegram channel names may represent publishers "
            "rather than individual users."

        ],

        "signals": events[:100]

    }


# ==========================================================
# JSON EXPORT
# ==========================================================

def save_export(result, output_path):

    output_path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    temp = output_path.with_suffix(".json.tmp")

    try:

        temp.write_text(
            json.dumps(
                result,
                ensure_ascii=False,
                indent=2
            ),
            encoding="utf-8"
        )

        temp.replace(output_path)

    finally:

        temp.unlink(missing_ok=True)


# ==========================================================
# MAIN
# ==========================================================

def legacy_main(argv=None):

    parser = argparse.ArgumentParser(
        description="Bot and coordination signal monitor"
    )

    parser.add_argument(
        "--db",
        type=Path,
        default=DEFAULT_DB
    )

    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT
    )

    parser.add_argument(
        "--days",
        type=int,
        default=30
    )

    parser.add_argument(
        "--window-minutes",
        type=int,
        default=60
    )

    parser.add_argument(
        "--min-authors",
        type=int,
        default=3
    )

    parser.add_argument("--similarity-threshold", type=float, default=0.85)

    args = parser.parse_args(argv)
    if not 0 < args.similarity_threshold <= 1:
        parser.error("--similarity-threshold must be in (0, 1]")

    if args.days < 1:
        parser.error("--days must be positive")

    rows, reference = load_posts(
        args.db,
        args.days
    )

    result = analyze(
        rows,
        window_minutes=args.window_minutes,
        min_authors=args.min_authors,
        reference=reference,
        similarity_threshold=args.similarity_threshold
    )

    save_export(result, args.output)

    print("=" * 60)
    print("MIGRATION OSINT - BOT COORDINATION ANALYSIS")
    print("=" * 60)

    print(f"Collected posts: {result['total_posts']}")
    print(f"Analyzed posts: {result['analyzed_posts']}")
    print(f"Distinct authors: {result['distinct_authors']}")
    print(f"Signals: {result['coordination_signal_groups']}")
    print(f"Cross-platform: {result['cross_platform_signals']}")
    print(f"Recurring pairs: {result['recurring_coordination']['pair_count']}")
    print(f"Similar text pairs: {result['similar_text_coordination']['matching_post_pairs']}")
    print(f"Output: {args.output}")

    return result


# V7.1 URL validation and V8–V11 extensions
from html import unescape
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
from statistics import median, pstdev


def canonical_url(raw):
    try:
        raw = unescape(str(raw or '')).strip().rstrip('.,;!?)]}>\"\'')
        if any(c.isspace() for c in raw): return None
        u = urlsplit(raw)
        if u.scheme not in ('http','https') or u.username is not None or u.password is not None: return None
        host = (u.hostname or '').lower().rstrip('.').encode('idna').decode('ascii')
        if host.startswith('www.'): host = host[4:]
        labels = host.split('.')
        if len(labels)<2 or len(host)>253 or not all(re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', x) for x in labels): return None
        if not re.fullmatch(r'(?:[a-z]{2,63}|xn--[a-z0-9-]{2,59})',labels[-1]): return None
        if host in {'t.co','bit.ly','tinyurl.com','ow.ly','buff.ly','goo.gl','is.gd','cutt.ly','rb.gy','shorturl.at','lnkd.in'}: return None
        tracking={'fbclid','gclid','dclid','msclkid','mc_cid','mc_eid','igshid','yclid','_hsenc','_hsmi'}
        query=urlencode(sorted((k,v) for k,v in parse_qsl(u.query,keep_blank_values=True) if not k.lower().startswith('utm_') and k.lower() not in tracking))
        port=u.port
        netloc=host+(f':{port}' if port is not None and (u.scheme,port) not in {('http',80),('https',443)} else '')
        return urlunsplit(('https',netloc,u.path or '/',query,''))
    except (ValueError,UnicodeError,TypeError): return None


def extract_embedded_urls(text):
    raw=re.findall(r'https?://[^\s<>\"\']+',unescape(str(text or '')),re.I)
    values=[canonical_url(x) for x in raw]
    return {x for x in values if x},len(raw),values.count(None)


def prepare_posts(rows,min_chars=45):
    out=[]
    for row in rows:
        a=author_key(row); t=row.get('_date') or as_utc(row.get('published_at')); n=normalize(row.get('text'))
        if a and t and len(n)>=min_chars:
            out.append(dict(author=a,time=t,norm=n,hash=hashlib.sha256(n.encode()).hexdigest(),row=row))
    return sorted(out,key=lambda x:x['time'])


def extended_network(prepared,window_minutes=120,similarity_threshold=.85):
    window=timedelta(minutes=window_minutes); active=deque(); index=defaultdict(set); records={}
    edges=defaultdict(lambda:dict(exact=set(),similar=set(),urls=set(),dates=set(),lags=[])); daily=Counter()
    for i,item in enumerate(prepared):
        while active and item['time']-records[active[0]][0]['time']>window:
            old=active.popleft(); _,grams=records.pop(old)
            for g in grams:
                index[g].discard(old)
                if not index[g]: del index[g]
        n=item['norm']; grams={n[j:j+3] for j in range(len(n)-2)}; overlap=Counter()
        for g in grams: overlap.update(index.get(g,()))
        for j,k in overlap.items():
            other,og=records[j]
            if item['author']==other['author'] or k/(len(grams)+len(og)-k)<similarity_threshold: continue
            e=edges[tuple(sorted((item['author'],other['author'])))]; h=item['hash']; oh=other['hash']
            if h==oh: e['exact'].add(h)
            else: e['similar'].add(tuple(sorted((h,oh))))
            day=item['time'].date().isoformat(); e['dates'].add(day); daily[day]+=1
            e['lags'].append((item['time']-other['time']).total_seconds())
        records[i]=(item,grams); active.append(i)
        for g in grams: index[g].add(i)
    links=defaultdict(list)
    for item in prepared:
        urls,_,_=extract_embedded_urls(item['row'].get('text')); urls.discard(canonical_url(item['row'].get('url')))
        for u in urls: links[u].append((item['time'],item['author']))
    for u,items in links.items():
        items.sort()
        for i,(t,a) in enumerate(items):
            for j in range(i+1,len(items)):
                tt,b=items[j]
                if tt-t>window: break
                if a==b: continue
                e=edges[tuple(sorted((a,b)))]; e['urls'].add(u); e['dates'].add(tt.date().isoformat())
    graph=defaultdict(set); patterns=[]; platforms=Counter()
    for (a,b),e in edges.items():
        n,m,u=map(lambda k:len(e[k]),('exact','similar','urls'))
        if len(e['dates'])<2 or max(n,m,u)<2: continue
        graph[a].add(b); graph[b].add(a); p=sorted({a[0],b[0]}); platforms.update(p)
        patterns.append(dict(platforms=p,exact_texts=n,similar_text_pairs=m,shared_urls=u,active_days=len(e['dates']),median_lag_seconds=median(e['lags']) if e['lags'] else None,cross_platform=a[0]!=b[0]))
    seen=set(); sizes=[]
    for node in graph:
        if node in seen: continue
        stack=[node]; seen.add(node); size=0
        while stack:
            cur=stack.pop(); size+=1
            for nxt in graph[cur]-seen: seen.add(nxt); stack.append(nxt)
        sizes.append(size)
    patterns.sort(key=lambda p:(-p['active_days'],-p['exact_texts'],-p['similar_text_pairs'],-p['shared_urls'],p['platforms']))
    return dict(candidate_author_pairs=len(edges),edge_count=len(patterns),node_count=len(graph),component_count=len(sizes),component_sizes=sorted(sizes,reverse=True),largest_component=max(sizes,default=0),cross_platform_edges=sum(p['cross_platform'] for p in patterns),platform_edges=dict(platforms),daily_text_pair_observations=dict(sorted(daily.items())),top_patterns=patterns[:100],minimum_active_days=2,method='Repeated matching content across distinct days; exploratory, not proof of collaboration.')


def behavior_analysis(rows):
    activity=defaultdict(list); hourly=defaultdict(Counter); results=defaultdict(lambda:dict(observed_authors=0,eligible_authors=0,regular_interval_patterns=0,high_volume_patterns=0,burst_patterns=0))
    for row in rows:
        a=author_key(row); t=row.get('_date') or as_utc(row.get('published_at'))
        if a and t: activity[a].append(t); hourly[a[0]][t.hour]+=1
    for a,times in activity.items():
        r=results[a[0]]; r['observed_authors']+=1; times.sort()
        if len(times)<10: continue
        r['eligible_authors']+=1
        intervals=[(y-x).total_seconds() for x,y in zip(times,times[1:])]; positive=[x for x in intervals if x>0]
        if len(positive)>=9 and pstdev(positive)/(sum(positive)/len(positive))<=.15: r['regular_interval_patterns']+=1
        if max(Counter(t.date() for t in times).values())>=30: r['high_volume_patterns']+=1
        left=0; burst=0
        for right,t in enumerate(times):
            while t-times[left]>timedelta(minutes=10): left+=1
            burst=max(burst,right-left+1)
        if burst>=10: r['burst_patterns']+=1
    return dict(platforms=dict(results),hourly_activity_utc={p:{str(h):c[h] for h in range(24)} for p,c in hourly.items()},parameters=dict(minimum_observed_posts=10,regularity_cv_threshold=.15,high_volume_daily_threshold=30,burst_minutes=10,burst_post_threshold=10),limitations=['Observed sample only; legitimate scheduled publishers may match.'])

TOPICS={
'migration_routes':['migration route','ruta migratoria','route migratoire','migrációs útvonal','canary islands','canarias','ceuta','melilla','lampedusa','mediterranean','طريق الهجرة'],
'border_security':['border security','border crossing','border control','frontera','contrôle aux frontières','határvédelem','határátlépés','مراقبة الحدود'],
'human_smuggling':['human smuggling','migrant smuggling','people smugglers','passeurs','tráfico de migrantes','embercsempészet','تهريب المهاجرين'],
'migration_policy':['migration policy','immigration policy','asylum policy','deportation','politique migratoire','política migratoria','migrációs politika','kitoloncolás','سياسة الهجرة'],
'humanitarian_situation':['humanitarian crisis','rescue operation','refugee camp','missing migrants','crisis humanitaria','crise humanitaire','humanitárius válság','أزمة إنسانية'],
'security_related':['security threat','terrorism','organized crime','violent incident','amenaza de seguridad','menace sécuritaire','biztonsági fenyegetés','تهديد أمني'],
'pro_migration_messaging':['refugees welcome','no human is illegal','welcome refugees','bienvenue aux réfugiés'],
'anti_migration_messaging':['stop immigration','stop illegal immigration','close the borders','stop migration','állítsuk meg a migrációt'],
'verification_related':['fake news','disinformation','misinformation','fact check','désinformation','desinformación','dezinformáció','álhír']}
TOPIC_RE={k:re.compile(r'(?<!\w)(?:'+'|'.join(re.escape(normalize(v)) for v in vs)+r')(?!\w)') for k,vs in TOPICS.items()}

def narrative_analysis(prepared):
    counts=Counter(); platforms=defaultdict(Counter); daily=defaultdict(Counter); categorized=0
    for item in prepared:
        labels=[k for k,p in TOPIC_RE.items() if p.search(item['norm'])]; categorized+=bool(labels)
        counts.update(labels); platforms[item['author'][0]].update(labels); daily[item['time'].date().isoformat()].update(labels)
    return dict(analyzed_posts=len(prepared),categorized_posts=categorized,uncategorized_posts=len(prepared)-categorized,topic_counts=dict(counts),platform_topics={k:dict(v) for k,v in platforms.items()},daily_topics={k:dict(v) for k,v in sorted(daily.items())},method='Multilingual keyword-based multi-label classification',limitations=['Mentions do not establish endorsement or falsehood; incomplete language coverage.'])


def historical_analysis(prepared,reference,window_minutes=120,min_authors=2):
    groups=defaultdict(list); events=[]; window=timedelta(minutes=window_minutes)
    for item in prepared: groups[item['hash']].append(item)
    for h,items in groups.items():
        items.sort(key=lambda x:x['time']); left=0
        while left<len(items):
            end=left+1
            while end<len(items) and items[end]['time']-items[left]['time']<=window: end+=1
            if len({x['author'] for x in items[left:end]})<min_authors: left+=1; continue
            events.append((items[left]['time'],h)); left=end
    earliest=min((x['time'] for x in prepared),default=None); periods={}
    for days in (1,7,30,90):
        start=reference-timedelta(days=days); prev=start-timedelta(days=days)
        n=sum(start<x['time']<=reference for x in prepared); m=sum(prev<x['time']<=start for x in prepared)
        c=Counter(h for t,h in events if start<t<=reference); p=Counter(h for t,h in events if prev<t<=start)
        a=sum(c.values()); b=sum(p.values()); cr=1000*a/n if n else None; pr=1000*b/m if m else None
        ok=bool(earliest and earliest<=prev and n and m); common=c.keys()&p.keys()
        periods[str(days)]=dict(current_posts=n,previous_posts=m,current_signals=a,previous_signals=b,current_signals_per_1000_posts=round(cr,3) if cr is not None else None,previous_signals_per_1000_posts=round(pr,3) if pr is not None else None,comparison_available=ok,new_in_current_period=len(c.keys()-p.keys()) if ok else None,recurring_patterns=len(common) if ok else None,strengthening_patterns=sum(c[k]/n>p[k]/m for k in common) if ok else None,weakening_patterns=sum(c[k]/n<p[k]/m for k in common) if ok else None,rate_change_percent=round(100*(cr-pr)/pr,2) if ok and pr else None)
    return dict(reference_at=reference.isoformat(),earliest_observed_post=earliest.isoformat() if earliest else None,periods_days=periods,method='Equal-length periods, exact text windows, volume normalized',limitations=['Observed date span does not prove continuous collection; new means absent from previous period.'])


def analyze_v11(rows,reference,window_minutes=120,min_authors=2,similarity_threshold=.85,history_rows=None):
    result=analyze(rows,window_minutes=window_minutes,min_authors=min_authors,reference=reference,similarity_threshold=similarity_threshold)
    prepared=prepare_posts(rows)
    result.update(extended_network=extended_network(prepared,window_minutes,similarity_threshold),behavior_analysis=behavior_analysis(rows),narrative_analysis=narrative_analysis(prepared),historical_analysis=historical_analysis(prepare_posts(history_rows) if history_rows is not None else prepared,reference,window_minutes,min_authors))
    return result


def run_self_tests():
    assert canonical_url('https://www') is None
    assert canonical_url('https://www.example.com/news?utm_source=x')=='https://example.com/news'
    assert canonical_url('https://t.co/a') is None
    assert extract_embedded_urls('https://www https://example.com/a')[1:]==(2,1)
    ref=datetime(2026,12,10,tzinfo=timezone.utc)
    rows=[dict(source='reddit',author=a,text=f'Migration policy and border security research example number {d}.',published_at=(ref-timedelta(days=d)+timedelta(seconds=i)).isoformat(),source_post_id=f'{d}-{a}') for d in (2,4) for i,a in enumerate(('a','b'))]
    r=analyze_v11(rows,ref)
    assert r['extended_network']['edge_count']==1
    assert r['narrative_analysis']['categorized_posts']==4
    assert r['historical_analysis']['periods_days']['7']['current_signals']==2
    assert not r['historical_analysis']['periods_days']['90']['comparison_available']
    assert r['behavior_analysis']['platforms']['reddit']['observed_authors']==2
    assert extended_network([])['edge_count']==0
    print('V11 self-tests passed')


def main(argv=None):
    p=argparse.ArgumentParser(description='Bot coordination V11.0')
    p.add_argument('--db',type=Path,default=DEFAULT_DB); p.add_argument('--output',type=Path,default=DEFAULT_OUTPUT)
    p.add_argument('--days',type=int,default=90); p.add_argument('--window-minutes',type=int,default=120); p.add_argument('--min-authors',type=int,default=2); p.add_argument('--similarity-threshold',type=float,default=.85); p.add_argument('--self-test',action='store_true')
    a=p.parse_args(argv)
    if a.days<1 or a.window_minutes<1 or a.min_authors<2 or not 0<a.similarity_threshold<=1: p.error('Invalid thresholds')
    run_self_tests()
    if a.self_test: return
    rows,ref=load_posts(a.db,a.days); history,_=load_posts(a.db,max(180,a.days),as_of=ref)
    result=analyze_v11(rows,ref,a.window_minutes,a.min_authors,a.similarity_threshold,history)
    save_export(result,a.output)
    for k in ('analyzed_posts','coordination_signal_groups','extended_network','behavior_analysis','narrative_analysis','historical_analysis'):
        v=result[k]; print(k, {x:y for x,y in v.items() if x not in ('top_patterns','daily_topics','daily_text_pair_observations','hourly_activity_utc')} if isinstance(v,dict) else v)
    return result

if __name__=='__main__': main()
