"""Public source metadata already returned by X/Telegram collectors.

The optional companion table is separate from collected_posts. Keep original
display names (including non-Latin scripts) and platform-provided numeric IDs.
No inferred names, cross-platform identity linking, or additional API calls.
"""

import re


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS collected_post_author_metadata (
    source TEXT NOT NULL,
    source_post_id TEXT NOT NULL,
    author_display_name TEXT,
    author_platform_id TEXT,
    PRIMARY KEY (source, source_post_id),
    CHECK (author_display_name IS NOT NULL OR author_platform_id IS NOT NULL)
)
"""

UPSERT_SQL = """
INSERT INTO collected_post_author_metadata
    (source, source_post_id, author_display_name, author_platform_id)
VALUES (?, ?, ?, ?)
ON CONFLICT(source, source_post_id) DO UPDATE SET
    author_display_name = COALESCE(
        excluded.author_display_name,
        collected_post_author_metadata.author_display_name
    ),
    author_platform_id = COALESCE(
        excluded.author_platform_id,
        collected_post_author_metadata.author_platform_id
    )
WHERE collected_post_author_metadata.author_platform_id IS NULL
   OR excluded.author_platform_id IS NULL
   OR collected_post_author_metadata.author_platform_id = excluded.author_platform_id
"""

SUMMARY_SQL = """
SELECT source, COUNT(*), COUNT(author_display_name), COUNT(author_platform_id)
FROM collected_post_author_metadata
GROUP BY source
ORDER BY source
"""


def create_author_metadata_schema(execute):
    """Add the optional table idempotently; change no existing table."""
    execute(SCHEMA_SQL)


def _trim(value, limit):
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not value or len(value) > limit or "\x00" in value:
        return None
    return value


def extract_author_metadata(post, source):
    """Return observed metadata, not guesses or username fallbacks."""
    if source not in ("X", "TELEGRAM"):
        return None, None

    display_name = _trim(post.get("author_name"), 1024)
    handle = _trim(post.get("author"), 1024)
    raw_id = post.get("author_id")
    if type(raw_id) is int:
        raw_id = str(raw_id)
    platform_id = _trim(raw_id, 64)
    # Telegram may fall back to its username when it has no numeric ID.
    # Such a fallback is not a stable platform ID.
    if not platform_id or not re.fullmatch(r"[1-9][0-9]{0,63}", platform_id):
        platform_id = None

    # Both collectors/backfill paths may substitute a handle or ID for
    # a missing display name. It gives no extra name-search information.
    # Never overwrite a previously observed real name with the fallback.
    if display_name and (
        (handle and display_name.casefold() == handle.casefold())
        or display_name == platform_id
    ):
        display_name = None

    return display_name, platform_id


def store_author_metadata(execute, post, source, source_post_id):
    """Upsert in the caller's existing transaction; never commit here."""
    display_name, platform_id = extract_author_metadata(post, source)
    if display_name is None and platform_id is None:
        return
    execute(
        UPSERT_SQL,
        (source, source_post_id, display_name, platform_id),
    )


def author_metadata_summary(execute):
    """Aggregate only, so CI logs do not expose account names or IDs."""
    return list(execute(SUMMARY_SQL))
