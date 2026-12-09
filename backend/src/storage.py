from sqlalchemy import MetaData, create_engine, text

from src.settings import DATABASE_URL

metadata = MetaData()
engine = create_engine(DATABASE_URL, pool_pre_ping=True, connect_args={"connect_timeout": 5})


def initialize():
    # The transaction lock makes schema creation safe during concurrent API restarts.
    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(1373212001)"))
        metadata.create_all(conn)
        # Deployments created before run deduplication need the new column before
        # the unique index exists; an additive migration is enough here.
        conn.execute(text("ALTER TABLE runs ADD COLUMN IF NOT EXISTS dedupe_key VARCHAR(64)"))
        conn.execute(text(
            "CREATE UNIQUE INDEX IF NOT EXISTS ix_runs_dedupe_key ON runs (dedupe_key)"
        ))


def ping():
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
