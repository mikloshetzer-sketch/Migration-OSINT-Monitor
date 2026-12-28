"""
Migration OSINT Monitor

File:
init_db.py

Description:
Creates the SQLite database and all tables.
"""

from database.database import engine
from database.models import Base
from database.author_metadata import create_author_metadata_schema
from database.native_share_metadata import create_native_share_schema


def initialize_database():
    """
    Create all database tables if they do not already exist.
    """

    Base.metadata.create_all(
        bind=engine
    )

    # Additive, idempotent and compatible with older cached source DBs.
    with engine.begin() as connection:
        create_author_metadata_schema(connection.exec_driver_sql)
        create_native_share_schema(connection.exec_driver_sql)

    print(
        "Database initialized successfully."
    )


if __name__ == "__main__":
    initialize_database()
