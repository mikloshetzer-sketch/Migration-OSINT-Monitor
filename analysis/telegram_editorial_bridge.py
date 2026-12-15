
"""Archive collected Telegram posts for editorial review only.

Version: 2.1

Supports large GitHub JSON archives through the shared JSON reader.

No AI calls here: the shared enrich_editorial_ai_hu module handles all sources.
Source Intelligence and operational classifications remain untouched.
"""

import base64
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import json
import os
import sys
import time
from zoneinfo import ZoneInfo

from database.database import get_session
from database.models import CollectedPost

from analysis.enrich_editorial_ai_hu import (
    github,
    read_json,
    GITHUB_MAX_FILE_SIZE,
)


VERSION = '2.1'

TZ = ZoneInfo('Europe/Budapest')

MAX_POSTS = max(
    1,
    min(
        1000,
        int(os.getenv('TELEGRAM_EDITORIAL_MAX_POSTS', '150'))
    )
)

MAX_WRITE_ATTEMPTS = 5


# =====================================================
# TIMESTAMP NORMALIZATION
# =====================================================

def iso(value):
    """
    Converts timestamps to timezone-aware UTC.
    """

    if value is None:
        return None

    if value.tzinfo is None:
        value = value.replace(
            tzinfo=timezone.utc
        )

    return value.astimezone(
        timezone.utc
    ).isoformat()


# =====================================================
# RECORD IDENTIFICATION
# =====================================================

def key(item):
    """
    Creates a stable Telegram record identifier.
    """

    return 'TELEGRAM:' + str(
        item['source_post_id']
    )


# =====================================================
# DATABASE COLLECTION
# =====================================================

def collect():
    """
    Collects recent Telegram posts from the existing
    SQLite database.

    No database records are modified.
    """

    session = get_session()

    try:

        cutoff = (
            datetime.now(timezone.utc)
            - timedelta(days=7)
        ).replace(tzinfo=None)

        posts = (

            session.query(CollectedPost)

            .filter(
                CollectedPost.source == 'TELEGRAM'
            )

            .filter(
                CollectedPost.last_collected_at >= cutoff
            )

            .order_by(
                CollectedPost.last_collected_at.desc()
            )

            .limit(MAX_POSTS)

            .all()
        )

        by_day = defaultdict(dict)

        skipped = 0

        for p in posts:

            if (
                not p.source_post_id
                or not (p.text or '').strip()
            ):

                skipped += 1
                continue

            stamp = (

                p.first_collected_at

                or p.published_at

                or p.last_collected_at
            )

            if stamp is None:

                skipped += 1
                continue

            if stamp.tzinfo is None:

                stamp = stamp.replace(
                    tzinfo=timezone.utc
                )

            day = stamp.astimezone(
                TZ
            ).date().isoformat()

            item = {

                'source': 'TELEGRAM',

                'source_post_id': str(
                    p.source_post_id
                ),

                'post_id': str(
                    p.source_post_id
                ),

                'author': p.author,

                'text': p.text,

                'language': p.language,

                'published_at': iso(
                    p.published_at
                ),

                'first_collected_at': iso(
                    p.first_collected_at
                ),

                'last_collected_at': iso(
                    p.last_collected_at
                ),

                'url': p.url,

                'source_url': p.url,

                'editorial_review_only': True,

                'is_operational': p.is_operational,

                'is_noise': p.is_noise
            }

            by_day[day][key(item)] = item

        print(
            f'TELEGRAM COLLECTION SUMMARY | '
            f'candidates={len(posts)} | '
            f'skipped={skipped} | '
            f'days={len(by_day)}'
        )

        return by_day, len(posts)

    finally:

        session.close()


# =====================================================
# ARCHIVE VALIDATION
# =====================================================

def validate_archive(archive, day, path):
    """
    Validates an existing archive before modification.

    Invalid archives are never silently overwritten.
    """

    if not isinstance(archive, dict):

        raise RuntimeError(
            f'Invalid archive object: {path}'
        )

    if archive.get('date') != day:

        raise RuntimeError(
            f'Unexpected archive date: {path}'
        )

    if archive.get('schema_version') != 1:

        raise RuntimeError(
            f'Unexpected archive schema: {path}'
        )

    if (
        'telegram_posts' in archive
        and not isinstance(
            archive['telegram_posts'],
            list
        )
    ):

        raise RuntimeError(
            f'Invalid telegram_posts array: {path}'
        )


# =====================================================
# SAFE ARCHIVE UPDATE
# =====================================================

def append_archive(day, items):
    """
    Appends new Telegram records to the daily archive.

    Features:
    - Shared large-file JSON reader
    - Existing archive validation
    - Duplicate prevention
    - SHA-based conflict handling
    - Preservation of all existing archive sections
    """

    path = f'archive/{day}.json'

    for attempt in range(MAX_WRITE_ATTEMPTS):

        print(
            f'TELEGRAM ARCHIVE CHECK | '
            f'path={path} | '
            f'attempt={attempt + 1}'
        )

        # Use the shared JSON reader.
        # Supports Base64 and RAW downloads.

        archive, sha = read_json(path)

        if archive is None:

            archive = {

                'schema_version': 1,

                'date': day
            }

            print(
                f'TELEGRAM NEW ARCHIVE | '
                f'path={path}'
            )

        else:

            validate_archive(
                archive,
                day,
                path
            )

        target = archive.setdefault(
            'telegram_posts',
            []
        )

        if not isinstance(target, list):

            raise RuntimeError(
                f'Invalid telegram_posts array: {path}'
            )

        existing_count = len(target)

        seen = {

            key(item)

            for item in target

            if isinstance(item, dict)

            and item.get('source_post_id')
        }

        additions = [

            item

            for record_key, item in items.items()

            if record_key not in seen
        ]

        duplicates = len(items) - len(additions)

        print(
            f'TELEGRAM ARCHIVE SUMMARY | '
            f'date={day} | '
            f'existing={existing_count} | '
            f'candidates={len(items)} | '
            f'duplicates={duplicates} | '
            f'new={len(additions)}'
        )

        if not additions:

            return 0

        # Preserve every existing archive section.
        # Only append new Telegram records.

        target.extend(additions)

        archive['last_archived_at'] = (
            datetime.now(timezone.utc).isoformat()
        )

        raw = (

            json.dumps(
                archive,
                ensure_ascii=False,
                indent=2
            )

            + '\n'

        ).encode('utf-8')

        if len(raw) > GITHUB_MAX_FILE_SIZE:

            raise RuntimeError(
                f'Archive exceeds supported '
                f'GitHub file size: {path}'
            )

        payload = {

            'message': (
                f'Append Telegram editorial records {day}'
            ),

            'content': base64.b64encode(
                raw
            ).decode('ascii')
        }

        if sha:

            payload['sha'] = sha

        try:

            github(
                'PUT',
                path,
                payload
            )

            print(
                f'TELEGRAM ARCHIVE SAVED | '
                f'path={path} | '
                f'size={len(raw):,} bytes | '
                f'added={len(additions)} | '
                f'total={len(target)}'
            )

            return len(additions)

        except RuntimeError as exc:

            conflict = (

                'HTTP 409' in str(exc)

                or 'HTTP 422' in str(exc)
            )

            if (
                not conflict

                or attempt == MAX_WRITE_ATTEMPTS - 1
            ):

                raise

            wait = min(
                2 ** attempt,
                12
            )

            print(
                f'TELEGRAM ARCHIVE WRITE CONFLICT | '
                f'path={path} | '
                f'retry_in={wait}s',
                file=sys.stderr
            )

            # Reload the latest archive on the next
            # attempt and recalculate additions.

            time.sleep(wait)

    raise RuntimeError(
        f'Unable to update archive: {path}'
    )


# =====================================================
# MAIN PROCESS
# =====================================================

def main():

    print(
        f'Telegram Editorial Bridge v{VERSION}'
    )

    if not os.getenv('EDITORIAL_GITHUB_TOKEN'):

        raise RuntimeError(
            'EDITORIAL_GITHUB_TOKEN is required'
        )

    print(
        f'TELEGRAM EDITORIAL CONFIG | '
        f'max_posts={MAX_POSTS} | '
        f'lookback_days=7 | '
        f'large_file_support=enabled'
    )

    by_day, total = collect()

    print(
        f'Telegram CollectedPost candidates: {total}'
    )

    added = 0

    processed_days = 0

    for day, items in sorted(by_day.items()):

        count = append_archive(
            day,
            items
        )

        added += count

        processed_days += 1

        print(
            f'{day}: {count} Telegram posts archived'
        )

    print(
        f'Telegram editorial archive complete: '
        f'{added} added. '
        f'AI handled by unified module.'
    )

    print(
        f'TELEGRAM EDITORIAL FINAL SUMMARY | '
        f'candidates={total} | '
        f'processed_days={processed_days} | '
        f'new_records={added} | '
        f'status=SUCCESS'
    )


if __name__ == '__main__':

    try:

        main()

    except Exception as exc:

        print(
            f'TELEGRAM EDITORIAL BRIDGE ERROR: {exc}',
            file=sys.stderr
        )

        sys.exit(1)

