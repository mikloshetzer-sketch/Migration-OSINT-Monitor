
"""Unified Hungarian editorial AI for every archived source, including Telegram.

Version: 2.1

Supports large GitHub JSON files.
Editorial only: does not affect Source Intelligence, operational classification,
or publication decisions. Results are append-only in the editorial repository.
"""

from __future__ import annotations

import base64
import hashlib
from datetime import datetime, timedelta, timezone
import json
import os
import sys
import time

from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo


REPO = os.getenv(
    'EDITORIAL_PRIVATE_REPO',
    'mikloshetzer-sketch/Migration-OSINT-Editorial-Private'
)

GITHUB_TOKEN = os.getenv('EDITORIAL_GITHUB_TOKEN', '')
OPENAI_KEY = os.getenv('OPENAI_API_KEY', '')

MODEL = os.getenv(
    'OPENAI_EDITORIAL_MODEL',
    'gpt-4.1-mini'
)

MAX_RECORDS = int(
    os.getenv('EDITORIAL_AI_MAX_RECORDS', '40')
)

LOOKBACK_DAYS = int(
    os.getenv('EDITORIAL_AI_LOOKBACK_DAYS', '7')
)

BATCH_SIZE = 6
SCHEMA_VERSION = 2
MODULE_VERSION = '2.1'

GITHUB_INLINE_LIMIT = 1024 * 1024
GITHUB_MAX_FILE_SIZE = 100 * 1024 * 1024

TZ = ZoneInfo('Europe/Budapest')

SECTIONS = (
    'information_signals',
    'live_events',
    'event_groups',
    'influence_signals',
    'early_warning_signals',
    'crossing_access_signals',
    'access_signals',
    'top_crossing_access_posts',
    'high_priority_intelligence',
    'telegram_posts'
)

CATEGORIES = {
    'MIGRATION_EVENT',
    'MOVEMENT_INTENT',
    'FACILITATION',
    'BORDER_SECURITY',
    'POLICY_LEGAL',
    'SOCIAL_DISCOURSE',
    'HUMANITARIAN',
    'BACKGROUND_HISTORICAL',
    'IRRELEVANT'
}

VERIFICATION = {
    'UNVERIFIED',
    'PARTIALLY_VERIFIED',
    'VERIFIED',
    'CONTRADICTED',
    'MANIPULATION_SUSPECTED'
}

PRIORITIES = {
    'HIGH',
    'MEDIUM',
    'LOW'
}


# =====================================================
# GITHUB API
# =====================================================

def github(method, path, payload=None):
    """
    GitHub Contents API.

    Uses object metadata for GET requests, allowing
    detection of files larger than the inline limit.
    """

    url = (
        f'https://api.github.com/repos/{REPO}'
        f'/contents/{quote(path, safe="/")}'
    )

    headers = {
        'Authorization': f'Bearer {GITHUB_TOKEN}',
        'Accept': (
            'application/vnd.github.object+json'
            if method == 'GET'
            else 'application/vnd.github+json'
        ),
        'User-Agent': 'migration-editorial-ai-hu',
        'X-GitHub-Api-Version': '2022-11-28'
    }

    body = (
        None
        if payload is None
        else json.dumps(
            payload,
            ensure_ascii=False
        ).encode('utf-8')
    )

    req = Request(
        url,
        headers=headers,
        data=body,
        method=method
    )

    try:

        with urlopen(req, timeout=60) as response:

            try:
                return json.load(response)

            except (ValueError, UnicodeError) as exc:

                raise RuntimeError(
                    f'Invalid GitHub API response: '
                    f'{method} {path}: {exc}'
                ) from exc

    except HTTPError as exc:

        if method == 'GET' and exc.code == 404:
            return None

        raise RuntimeError(
            f'GitHub {method} {path}: HTTP {exc.code}'
        ) from exc


# =====================================================
# LARGE FILE DOWNLOAD
# =====================================================

def github_raw(path):
    """
    Downloads raw file content from the authenticated
    GitHub Contents API.

    Supports files above the inline Base64 limit.
    """

    url = (
        f'https://api.github.com/repos/{REPO}'
        f'/contents/{quote(path, safe="/")}'
    )

    headers = {
        'Authorization': f'Bearer {GITHUB_TOKEN}',
        'Accept': 'application/vnd.github.raw+json',
        'User-Agent': 'migration-editorial-ai-hu',
        'X-GitHub-Api-Version': '2022-11-28'
    }

    req = Request(
        url,
        headers=headers,
        method='GET'
    )

    try:

        with urlopen(req, timeout=120) as response:

            raw = response.read(
                GITHUB_MAX_FILE_SIZE + 1
            )

    except HTTPError as exc:

        raise RuntimeError(
            f'GitHub RAW GET {path}: HTTP {exc.code}'
        ) from exc

    if not raw:

        raise RuntimeError(
            f'GitHub returned an empty raw file: {path}'
        )

    if len(raw) > GITHUB_MAX_FILE_SIZE:

        raise RuntimeError(
            f'GitHub file exceeds supported size: {path}'
        )

    return raw


def calculate_blob_sha(raw):
    """
    Calculates the Git blob SHA for downloaded bytes.

    Used to detect concurrent file modifications
    between metadata and raw-content requests.
    """

    prefix = f'blob {len(raw)}\0'.encode('ascii')

    return hashlib.sha1(
        prefix + raw
    ).hexdigest()


# =====================================================
# SAFE JSON READING
# =====================================================

def read_json(path):
    """
    Reads JSON files from the private editorial repository.

    Small files:
        Decode inline Base64 content.

    Large files:
        Download raw content through the authenticated API.

    Invalid files:
        Raise a descriptive exception.

    Existing files are never silently replaced
    with empty JSON objects after a read failure.
    """

    for attempt in range(4):

        result = github('GET', path)

        if result is None:

            return None, None

        if not isinstance(result, dict):

            raise RuntimeError(
                f'Unexpected GitHub metadata: {path}'
            )

        if result.get('type') != 'file':

            raise RuntimeError(
                f'GitHub path is not a file: {path}'
            )

        sha = result.get('sha')

        if not sha:

            raise RuntimeError(
                f'Missing GitHub file SHA: {path}'
            )

        try:

            size = int(result.get('size') or 0)

        except (ValueError, TypeError) as exc:

            raise RuntimeError(
                f'Invalid GitHub file size: {path}'
            ) from exc

        encoding = result.get('encoding')
        content = result.get('content')

        if size > GITHUB_MAX_FILE_SIZE:

            raise RuntimeError(
                f'File exceeds GitHub Contents API limit: '
                f'{path}, size={size}'
            )

        use_raw = (
            size > GITHUB_INLINE_LIMIT
            or encoding != 'base64'
            or not content
        )

        if use_raw:

            print(
                f'GITHUB LARGE FILE | '
                f'path={path} | '
                f'size={size:,} bytes | '
                f'method=RAW'
            )

            raw = github_raw(path)

        else:

            try:

                clean_content = ''.join(
                    content.split()
                )

                raw = base64.b64decode(
                    clean_content,
                    validate=True
                )

            except (ValueError, TypeError) as exc:

                raise RuntimeError(
                    f'Invalid Base64 content: {path}'
                ) from exc

        if not raw:

            raise RuntimeError(
                f'Empty JSON file: {path}'
            )

        downloaded_sha = calculate_blob_sha(raw)

        if (
            downloaded_sha != sha
            or len(raw) != size
        ):

            print(
                f'GITHUB FILE CHANGED | '
                f'path={path} | '
                f'attempt={attempt + 1}',
                file=sys.stderr
            )

            if attempt == 3:

                raise RuntimeError(
                    f'File changed during repeated '
                    f'read attempts: {path}'
                )

            time.sleep(2 ** attempt)

            continue

        try:

            decoded = raw.decode('utf-8-sig')

            obj = json.loads(decoded)

        except (ValueError, UnicodeError) as exc:

            raise RuntimeError(
                f'Invalid JSON file: {path} | '
                f'size={len(raw):,} bytes | '
                f'error={exc}'
            ) from exc

        if not isinstance(obj, dict):

            raise RuntimeError(
                f'Expected JSON object: {path}'
            )

        print(
            f'GITHUB JSON OK | '
            f'path={path} | '
            f'size={len(raw):,} bytes | '
            f'method={"RAW" if use_raw else "BASE64"}'
        )

        return obj, sha

    raise RuntimeError(
        f'Unable to read GitHub JSON file: {path}'
    )


# =====================================================
# SAFE JSON WRITING
# =====================================================

def save_json(path, obj, sha=None):
    """
    Saves AI reviews while preserving previously
    stored reviews and handling concurrent updates.
    """

    for attempt in range(7):

        latest, current_sha = read_json(path)

        if latest is not None:

            if not isinstance(
                latest.get('reviews'),
                dict
            ):

                raise RuntimeError(
                    f'Invalid existing reviews structure: '
                    f'{path}'
                )

        merged = dict(obj)

        if isinstance(latest, dict):

            merged['reviews'] = {
                **latest['reviews'],
                **obj.get('reviews', {})
            }

            for key, review in latest['reviews'].items():

                if (
                    isinstance(review, dict)
                    and review.get('schema_version')
                    == SCHEMA_VERSION
                ):

                    merged['reviews'][key] = review

            merged['legacy_reviews'] = {

                **obj.get('legacy_reviews', {}),

                **latest.get('legacy_reviews', {})

            } if isinstance(
                latest.get('legacy_reviews'),
                dict
            ) else obj.get(
                'legacy_reviews',
                {}
            )

        merged['schema_version'] = SCHEMA_VERSION

        raw = (
            json.dumps(
                merged,
                ensure_ascii=False,
                indent=2
            ) + '\n'
        ).encode('utf-8')

        if len(raw) > GITHUB_MAX_FILE_SIZE:

            raise RuntimeError(
                f'Output exceeds GitHub file limit: '
                f'{path}'
            )

        payload = {

            'message': (
                f'Update unified Hungarian '
                f'editorial AI: {path}'
            ),

            'content': base64.b64encode(
                raw
            ).decode('ascii')
        }

        if current_sha:

            payload['sha'] = current_sha

        try:

            github(
                'PUT',
                path,
                payload
            )

            obj.clear()
            obj.update(merged)

            print(
                f'GITHUB JSON SAVED | '
                f'path={path} | '
                f'size={len(raw):,} bytes | '
                f'reviews={len(merged.get("reviews", {}))}'
            )

            return

        except RuntimeError as exc:

            if (
                (
                    'HTTP 409' not in str(exc)
                    and 'HTTP 422' not in str(exc)
                )
                or attempt == 6
            ):

                raise

            print(
                f'GITHUB WRITE CONFLICT | '
                f'path={path} | '
                f'attempt={attempt + 1}',
                file=sys.stderr
            )

            time.sleep(
                min(2 ** attempt, 12)
            )


# =====================================================
# RECORD IDENTIFICATION
# =====================================================

def record_id(section, item):

    if section == 'telegram_posts':

        value = (
            item.get('source_post_id')
            or item.get('post_id')
        )

        return (
            f'telegram:{value}'
            if value
            else None
        )

    if section == 'information_signals':

        value = (
            item.get('timeline_id')
            or item.get('source_post_id')
            or item.get('id')
        )

        if not value:
            return None

        value = str(value)

        return (
            value
            if value.startswith('information:')
            else f'information:{value}'
        )

    if section == 'event_groups':

        value = (
            item.get('group_id')
            or item.get('id')
        )

        return (
            f'group:{value}'
            if value
            else None
        )

    value = (

        item.get('source_post_id')
        or item.get('event_id')
        or item.get('id')
        or item.get('record_id')
        or item.get('uuid')
        or item.get('post_id')
    )

    return (
        f'record:{value}'
        if value
        else None
    )


def candidates(archive):

    seen = {}

    for section in SECTIONS:

        for item in archive.get(section, []):

            if not isinstance(item, dict):
                continue

            rid = record_id(section, item)

            if not rid or rid in seen:
                continue

            content = str(

                item.get('text')
                or item.get('representative_text')
                or item.get('text_excerpt')
                or item.get('description')
                or ''

            ).strip()

            if not content:
                continue

            seen[rid] = {

                'id': rid,

                'source': str(
                    item.get('source') or ''
                ),

                'type': str(
                    item.get('signal_type')
                    or item.get('event_type')
                    or section
                ),

                'text': content[:1600]
            }

    return list(seen.values())


# =====================================================
# OPENAI EDITORIAL ANALYSIS
# =====================================================

def analyze_batch(batch):

    system = (

        'Migrációs OSINT szerkesztői előértékelő vagy. '
        'A bemenet nem ellenőrzött '
        'közösségi médiás állításokat is tartalmaz. '
        'MINDEN rekordhoz írj pontos magyar '
        'fordítást vagy hosszabb szöveg esetén hű, '
        '2–4 mondatos magyar összefoglalót. '

        'A tartalmi kategória egyike: '
        'MIGRATION_EVENT, MOVEMENT_INTENT, '
        'FACILITATION, BORDER_SECURITY, '
        'POLICY_LEGAL, SOCIAL_DISCOURSE, '
        'HUMANITARIAN, BACKGROUND_HISTORICAL, '
        'IRRELEVANT. '

        'Ellenőrzöttség: UNVERIFIED, '
        'PARTIALLY_VERIFIED, VERIFIED, CONTRADICTED, '
        'MANIPULATION_SUSPECTED. '

        'Egyetlen bejegyzés alapján rendszerint '
        'UNVERIFIED; VERIFIED csak valódi '
        'bizonyíték esetén. '

        'Politikai vélemény önmagában nem manipuláció. '

        'Prioritás: HIGH, MEDIUM, LOW. '

        'Ne találj ki tényeket, '
        'és ne hozz publikálási döntést. '

        'Az indoklást magyarul add meg. '

        'JSON objektumot adj results tömbbel. '

        'Minden rekordhoz kötelező: '
        'id, hu_text, content_category, '
        'verification_status, priority, reason_hu, '
        'verification_needed (boolean). '

        'Az id-t pontosan másold át.'
    )

    body = {

        'model': MODEL,

        'temperature': 0,

        'response_format': {
            'type': 'json_object'
        },

        'messages': [

            {
                'role': 'system',
                'content': system
            },

            {
                'role': 'user',
                'content': json.dumps(
                    {'records': batch},
                    ensure_ascii=False
                )
            }
        ]
    }

    req = Request(

        'https://api.openai.com/v1/chat/completions',

        data=json.dumps(
            body,
            ensure_ascii=False
        ).encode('utf-8'),

        headers={

            'Authorization': f'Bearer {OPENAI_KEY}',

            'Content-Type': 'application/json'
        },

        method='POST'
    )

    with urlopen(req, timeout=120) as response:

        answer = json.load(response)

    parsed = json.loads(
        answer['choices'][0]['message']['content']
    )

    items = parsed.get('results', [])

    if not isinstance(items, list):

        raise ValueError(
            'AI results must be an array'
        )

    allowed = {
        x['id']
        for x in batch
    }

    output = {}

    for item in items:

        if (
            not isinstance(item, dict)
            or item.get('id') not in allowed
        ):

            continue

        category = str(
            item.get('content_category', '')
        ).upper()

        verification = str(
            item.get('verification_status', '')
        ).upper()

        priority = str(
            item.get('priority', '')
        ).upper()

        hu = str(
            item.get('hu_text') or ''
        ).strip()

        reason = str(
            item.get('reason_hu') or ''
        ).strip()

        if (

            category not in CATEGORIES
            or verification not in VERIFICATION
            or priority not in PRIORITIES
            or not hu
            or not reason
        ):

            continue

        output[item['id']] = {

            'hu_text': hu,

            'content_category': category,

            'verification_status': verification,

            'priority': priority,

            'reason_hu': reason,

            'verification_needed': bool(
                item.get(
                    'verification_needed',
                    verification != 'VERIFIED'
                )
            ),

            'schema_version': SCHEMA_VERSION,

            'model': MODEL,

            'analyzed_at': datetime.now(
                timezone.utc
            ).isoformat()
        }

    return output


# =====================================================
# RESILIENT AI PROCESSING
# =====================================================

def analyze_resilient(batch):
    """
    Preserve valid results and retry only missing IDs.

    A malformed AI result must not discard other
    successfully reviewed posts.
    """

    pending = {

        record['id']: record

        for record in batch
    }

    accepted = {}

    for attempt in range(3):

        if not pending:
            break

        try:

            additions = analyze_batch(
                list(pending.values())
            )

            for rid, value in additions.items():

                if rid in pending:

                    accepted[rid] = value

                    del pending[rid]

        except Exception as exc:

            print(
                f'AI request attempt '
                f'{attempt + 1} failed: {exc}',
                file=sys.stderr
            )

        if pending and attempt < 2:

            print(
                f'AI retry {attempt + 1}: '
                f'{len(pending)} missing '
                f'of {len(batch)}',
                file=sys.stderr
            )

            time.sleep(
                3 * (2 ** attempt)
            )

    for rid, record in list(pending.items()):

        for attempt in range(2):

            try:

                additions = analyze_batch(
                    [record]
                )

                if rid in additions:

                    accepted[rid] = additions[rid]

                    del pending[rid]

                    break

            except Exception as exc:

                print(
                    f'AI single-record retry '
                    f'{rid} ({attempt + 1}): {exc}',
                    file=sys.stderr
                )

            if attempt == 0:

                time.sleep(2)

    if pending:

        print(
            f'EDITORIAL AI WARNING: '
            f'{len(pending)} records still unreviewed: '
            f'{list(pending)[:10]}',
            file=sys.stderr
        )

    return accepted


# =====================================================
# MAIN PROCESS
# =====================================================

def main():

    print(
        f'Unified Editorial AI v{MODULE_VERSION}'
    )

    if not GITHUB_TOKEN or not OPENAI_KEY:

        raise RuntimeError(
            'EDITORIAL_GITHUB_TOKEN and '
            'OPENAI_API_KEY are required'
        )

    if (
        not 1 <= MAX_RECORDS <= 500
        or not 1 <= LOOKBACK_DAYS <= 30
    ):

        raise ValueError(
            'EDITORIAL_AI_MAX_RECORDS must be '
            '1..500 and LOOKBACK_DAYS 1..30'
        )

    today = datetime.now(TZ).date()

    days = [

        (today - timedelta(days=i)).isoformat()

        for i in range(
            LOOKBACK_DAYS - 1,
            -1,
            -1
        )
    ]

    day_states = {}

    print(
        f'EDITORIAL CONFIG | '
        f'model={MODEL} | '
        f'max_records={MAX_RECORDS} | '
        f'lookback_days={LOOKBACK_DAYS}'
    )

    # Load archives once. The entire lookback
    # period shares one processing queue.

    for day in days:

        print(
            f'EDITORIAL ARCHIVE CHECK | day={day}'
        )

        archive, _ = read_json(
            f'archive/{day}.json'
        )

        if archive is None:

            print(
                f'{day}: archive not found'
            )

            continue

        path = f'ai_reviews/{day}.json'

        previous, sha = read_json(path)

        if previous is not None:

            if not isinstance(
                previous.get('reviews'),
                dict
            ):

                raise RuntimeError(
                    f'Invalid reviews structure: {path}'
                )

            result = previous

        else:

            result = {

                'schema_version': SCHEMA_VERSION,

                'date': day,

                'reviews': {}
            }

        if result.get(
            'schema_version',
            1
        ) < SCHEMA_VERSION:

            result['legacy_reviews'] = {

                **result.get('reviews', {}),

                **result.get('legacy_reviews', {})
            }

            result['schema_version'] = SCHEMA_VERSION

        # Reuse previously paid AI results under
        # legacy double-prefixed keys.

        migrated = 0

        archive_candidates = candidates(archive)

        for record in archive_candidates:

            rid = record['id']

            existing = result['reviews'].get(rid)

            if (

                isinstance(existing, dict)

                and str(
                    existing.get('hu_text') or ''
                ).strip()
            ):

                continue

            legacy = result['reviews'].get(

                rid.split(':', 1)[0] + ':' + rid
            )

            if (

                isinstance(legacy, dict)

                and str(
                    legacy.get('hu_text') or ''
                ).strip()
            ):

                result['reviews'][rid] = dict(legacy)

                migrated += 1

        if migrated:

            save_json(
                path,
                result,
                sha
            )

            _, sha = read_json(path)

            print(
                f'{day}: recovered {migrated} '
                f'legacy AI reviews without API calls'
            )

        pending = [

            r for r in archive_candidates

            if not isinstance(
                result['reviews'].get(r['id']),
                dict
            )

            or result['reviews'][r['id']].get(
                'schema_version'
            ) != SCHEMA_VERSION

            or not str(
                result['reviews'][r['id']].get(
                    'hu_text'
                ) or ''
            ).strip()
        ]

        day_states[day] = {

            'path': path,

            'result': result,

            'sha': sha,

            'pending': pending
        }

        print(
            f'EDITORIAL DAY SUMMARY | '
            f'date={day} | '
            f'candidates={len(archive_candidates)} | '
            f'existing_reviews={len(result["reviews"])} | '
            f'pending={len(pending)}'
        )

    # Reserve capacity for fresh posts while
    # gradually processing the historical backlog.

    current_day = today.isoformat()

    fresh = [

        (current_day, r)

        for r in day_states.get(
            current_day,
            {}
        ).get('pending', [])
    ]

    fresh.sort(

        key=lambda pair: (

            pair[1]['id'].startswith('telegram:'),

            pair[1]['id']
        )
    )

    backlog = []

    for day in days:

        if (
            day == current_day
            or day not in day_states
        ):

            continue

        backlog.extend(

            (day, r)

            for r in day_states[day]['pending']
        )

    backlog.sort(

        key=lambda pair: (

            not pair[1]['id'].startswith('telegram:'),

            pair[0],

            pair[1]['id']
        )
    )

    fresh_budget = (MAX_RECORDS + 1) // 2

    queue = (

        fresh[:fresh_budget]

        + backlog[
            :MAX_RECORDS - min(
                fresh_budget,
                len(fresh)
            )
        ]
    )

    if len(queue) < MAX_RECORDS:

        queue += fresh[
            fresh_budget:
        ][:MAX_RECORDS - len(queue)]

    if len(queue) < MAX_RECORDS:

        queue += backlog[

            MAX_RECORDS - min(
                fresh_budget,
                len(fresh)
            ):

        ][:MAX_RECORDS - len(queue)]

    print(
        f'EDITORIAL QUEUE | '
        f'fresh={len(fresh)} | '
        f'backlog={len(backlog)} | '
        f'selected={len(queue)}'
    )

    processed = 0

    telegram_processed = 0

    # Batch by day and save to the corresponding
    # daily review JSON without changing its schema.

    for day in days:

        items = [

            record

            for d, record in queue

            if d == day
        ]

        if not items:
            continue

        state = day_states[day]

        for start in range(
            0,
            len(items),
            BATCH_SIZE
        ):

            batch = items[
                start:start + BATCH_SIZE
            ]

            additions = analyze_resilient(batch)

            if not additions:

                print(
                    f'{day}: no valid AI results '
                    f'for this batch; '
                    f'will retry next run',
                    file=sys.stderr
                )

                continue

            state['result']['reviews'].update(
                additions
            )

            save_json(

                state['path'],

                state['result'],

                state['sha']
            )

            _, state['sha'] = read_json(
                state['path']
            )

            processed += len(additions)

            telegram_processed += sum(

                rid.startswith('telegram:')

                for rid in additions
            )

            print(
                f'{day}: saved '
                f'{len(additions)}/{len(batch)} '
                f'shared editorial AI reviews'
            )

    print(

        f'Unified editorial AI complete: '

        f'{processed} new reviews; '

        f'Telegram: {telegram_processed}; '

        f'lookback: {LOOKBACK_DAYS} days'
    )


if __name__ == '__main__':

    try:

        main()

    except Exception as exc:

        print(

            f'EDITORIAL AI ERROR: {exc}',

            file=sys.stderr
        )

        sys.exit(1)
