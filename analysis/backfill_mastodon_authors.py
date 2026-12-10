"""
Migration OSINT Monitor
Historical Mastodon author backfill.

Default mode: read-only dry run.
Use --apply to update missing author identifiers.
"""

import argparse
import re
import sqlite3

from pathlib import Path
from urllib.parse import urlsplit, unquote
from datetime import datetime, timezone


ROOT = Path(__file__).resolve().parents[1]

DEFAULT_DB = (
    ROOT / "database" / "migration_osint_monitor.db"
)

MISSING_AUTHOR = """
    UPPER(TRIM(source)) = 'MASTODON'
    AND (author IS NULL OR TRIM(author) = '')
"""


def extract_author_from_url(url):
    """Extract a federated account from a public status URL."""

    if not url:
        return None

    try:
        parsed = urlsplit(str(url).strip())
        host = parsed.hostname
    except ValueError:
        return None

    if parsed.scheme not in ("http", "https"):
        return None

    if not host:
        return None

    path = unquote(parsed.path)

    patterns = (
        r"^/@([^/]+)/[0-9]+/?$",
        r"^/users/([^/]+)/statuses/[0-9]+/?$",
    )

    account = None

    for pattern in patterns:
        match = re.fullmatch(pattern, path)

        if match:
            account = match.group(1)
            break

    if not account:
        return None

    if "@" in account:
        username, domain = account.rsplit("@", 1)
    else:
        username = account
        domain = host

    if not re.fullmatch(r"[A-Za-z0-9_]+", username):
        return None

    if not re.fullmatch(
        r"[A-Za-z0-9.-]+\.[A-Za-z0-9-]+",
        domain,
    ):
        return None

    result = f"{username.lower()}@{domain.lower()}"

    if len(result) > 255:
        return None

    return result


def self_test():
    """Check common Mastodon URL formats."""

    cases = [
        (
            "https://mastodon.social/@example/123",
            "example@mastodon.social",
        ),
        (
            "https://mstdn.social/@example/456",
            "example@mstdn.social",
        ),
        (
            "https://mastodon.social/users/example/statuses/789",
            "example@mastodon.social",
        ),
        (
            "https://mastodon.social/@example@mstdn.social/123",
            "example@mstdn.social",
        ),
        (
            "https://mastodon.social/@example",
            None,
        ),
        (
            "https://example.com/article/123",
            None,
        ),
        (
            None,
            None,
        ),
    ]

    for url, expected in cases:
        actual = extract_author_from_url(url)

        assert actual == expected, (
            f"Test failed: {url}: {actual} != {expected}"
        )

    print(f"Self-tests passed: {len(cases)}")


def create_backup(conn, db_path):
    """Create a consistent SQLite backup before modification."""

    timestamp = datetime.now(timezone.utc).strftime(
        "%Y%m%d_%H%M%S_%f"
    )

    backup_path = db_path.with_name(
        f"{db_path.stem}_before_author_backfill_"
        f"{timestamp}.db"
    )

    with sqlite3.connect(backup_path) as backup_conn:
        conn.backup(backup_conn)

    print(f"Backup created: {backup_path}")

    return backup_path


def run_backfill(db_path, apply=False):

    db_path = Path(db_path).resolve()

    if not db_path.is_file():
        raise FileNotFoundError(
            f"Database not found: {db_path}"
        )

    mode = "rw" if apply else "ro"

    uri = f"{db_path.as_uri()}?mode={mode}"

    conn = sqlite3.connect(
        uri,
        uri=True,
        timeout=30,
    )

    try:
        columns = {
            row[1]
            for row in conn.execute(
                "PRAGMA table_info(collected_posts)"
            )
        }

        required = {"id", "source", "author", "url"}

        if not required.issubset(columns):
            raise RuntimeError(
                "Unexpected collected_posts schema."
            )

        total = conn.execute(
            """
            SELECT COUNT(*)
            FROM collected_posts
            WHERE UPPER(TRIM(source)) = 'MASTODON'
            """
        ).fetchone()[0]

        rows = conn.execute(
            f"""
            SELECT id, url
            FROM collected_posts
            WHERE {MISSING_AUTHOR}
            """
        ).fetchall()

        updates = []
        unresolved = 0

        for row_id, url in rows:

            author = extract_author_from_url(url)

            if author:
                updates.append((author, row_id))
            else:
                unresolved += 1

        print("\n====================================")
        print("MASTODON AUTHOR BACKFILL")
        print("====================================")

        print(
            "Mode:",
            "APPLY" if apply else "DRY RUN",
        )

        print(f"Total Mastodon posts: {total:,}")
        print(f"Missing authors: {len(rows):,}")
        print(f"Recoverable authors: {len(updates):,}")
        print(f"Unresolved authors: {unresolved:,}")

        if rows:
            rate = len(updates) / len(rows) * 100
            print(f"Recovery rate: {rate:.2f}%")

        if not apply:
            print("\nNo database changes made.")
            return

        if not updates:
            print("\nNo recoverable authors found.")
            return

        create_backup(conn, db_path)

        conn.execute("BEGIN IMMEDIATE")

        try:
            cursor = conn.executemany(
                f"""
                UPDATE collected_posts
                SET author = ?
                WHERE id = ?
                AND {MISSING_AUTHOR}
                """,
                updates,
            )

            updated = cursor.rowcount

            remaining = conn.execute(
                f"""
                SELECT COUNT(*)
                FROM collected_posts
                WHERE {MISSING_AUTHOR}
                """
            ).fetchone()[0]

            conn.commit()

        except Exception:
            conn.rollback()
            raise

        print(f"\nUpdated rows: {updated:,}")
        print(f"Remaining missing authors: {remaining:,}")
        print("Database update completed.")

    finally:
        conn.close()


def main():

    parser = argparse.ArgumentParser(
        description="Recover missing Mastodon authors."
    )

    parser.add_argument(
        "--db",
        type=Path,
        default=DEFAULT_DB,
        help="Path to SQLite database.",
    )

    parser.add_argument(
        "--apply",
        action="store_true",
        help="Apply changes after creating a backup.",
    )

    parser.add_argument(
        "--self-test",
        action="store_true",
        help="Run URL extraction tests only.",
    )

    args = parser.parse_args()

    self_test()

    if args.self_test:
        return

    run_backfill(
        db_path=args.db,
        apply=args.apply,
    )


if __name__ == "__main__":
    main()
