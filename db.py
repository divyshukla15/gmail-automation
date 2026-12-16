"""Database layer for Neon (Postgres).

The connection address comes from DATABASE_URL in your .env file (never in the code).
Run `python db.py` to check the connection and create the empty tables.
"""
import os
from contextlib import contextmanager
from urllib.parse import urlparse

import pandas as pd
import psycopg2
from dotenv import load_dotenv
from psycopg2.extras import execute_values

load_dotenv()

# Which database: dev (default) or prod. Choose per command, for example in PowerShell:
#   $env:DB_TARGET = "prod"; python db.py
TARGET = os.getenv("DB_TARGET", "dev").strip().lower()
if TARGET not in ("dev", "prod"):
    raise SystemExit("DB_TARGET must be dev or prod.")
_VAR = "DATABASE_URL_PROD" if TARGET == "prod" else "DATABASE_URL"
DATABASE_URL = os.getenv(_VAR)
if not DATABASE_URL:
    raise SystemExit(f"{_VAR} is missing. Add it to your .env file.")


def _core_host(url):
    return (urlparse(url).hostname or "").replace("-pooler", "")


_other = os.getenv("DATABASE_URL" if TARGET == "prod" else "DATABASE_URL_PROD")
if _other and _core_host(_other) == _core_host(DATABASE_URL):
    raise SystemExit("DATABASE_URL and DATABASE_URL_PROD point to the same database. "
                     "Fix your .env so dev and prod are different branches.")

# Safe to print: the host only, never the password, plus which target you are on.
DB_LABEL = f"{urlparse(DATABASE_URL).hostname}  [{TARGET.upper()}]"

# Excel header -> DB column. Edit the left side if your headers differ.
COLUMN_MAP = {
    "Required For Mail": "required_for_mail",
    "Project": "project",
    "Product Name": "product_name",
    "Tower Code": "tower_code",
    "Unit Number": "unit_number",
    "Saleable Area": "saleable_area",
    "Unit Type": "unit_type",
    "Customer Ref. No.": "customer_ref_no",
    "Customer Name": "customer_name",
    "Corresponding Address": "corresponding_address",
    "Email": "email",
    "Unit Status Description": "unit_status_description",
    "Phone Numbers": "phone_numbers",
}

ID_COLS = {"Unit Number": str, "Customer Ref. No.": str,
           "Phone Numbers": str, "Tower Code": str}

# Only these must be in a sheet. The others are optional and are left empty when missing.
REQUIRED_DB_COLUMNS = ["required_for_mail", "project", "unit_number", "customer_name", "email", "phone_numbers"]
HEADER_OF = {v: k for k, v in COLUMN_MAP.items()}  # db column -> Excel heading

SCHEMA = """
CREATE TABLE IF NOT EXISTS units (
    unit_number             TEXT PRIMARY KEY,
    file_order              BIGINT NOT NULL,
    required_for_mail       SMALLINT CHECK (required_for_mail IN (0, 1)),
    project                 TEXT,
    product_name            TEXT,
    tower_code              TEXT,
    saleable_area           DOUBLE PRECISION,
    unit_type               TEXT,
    customer_ref_no         TEXT,
    customer_name           TEXT,
    corresponding_address   TEXT,
    email                   TEXT,
    unit_status_description TEXT,
    phone_numbers           TEXT,
    loaded_at               TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS units_email_idx   ON units (lower(btrim(email)));
CREATE INDEX IF NOT EXISTS units_project_idx ON units (project);

CREATE TABLE IF NOT EXISTS contacts (
    email          TEXT PRIMARY KEY,
    customer_name  TEXT,
    phone_numbers  TEXT,
    projects       TEXT,
    unit_numbers   TEXT,
    unit_count     INTEGER,
    status         TEXT NOT NULL DEFAULT 'queued'
                   CHECK (status IN ('queued', 'sent', 'failed', 'bounced', 'replied', 'unsubscribed')),
    account_used   SMALLINT CHECK (account_used BETWEEN 1 AND 50),
    batch_date     DATE,
    sent_time      TIMESTAMPTZ,
    reply_time     TIMESTAMPTZ,
    bounce_reason  TEXT,
    call_outcome   TEXT NOT NULL DEFAULT 'not called',
    notes          TEXT,
    follow_up_date DATE,
    created_at     TIMESTAMPTZ DEFAULT now(),
    updated_at     TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS batches (
    batch_date DATE PRIMARY KEY,
    created_at TIMESTAMPTZ DEFAULT now(),
    projects   TEXT,
    accounts   TEXT,
    cap        INTEGER,
    picked     INTEGER
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT
);

-- The email text is copied into the batch when it is reserved, so it cannot change mid-batch.
ALTER TABLE batches ADD COLUMN IF NOT EXISTS email_subject  TEXT;
ALTER TABLE batches ADD COLUMN IF NOT EXISTS email_body     TEXT;
ALTER TABLE batches ADD COLUMN IF NOT EXISTS email_opt_out  TEXT;

-- Up to 50 Gmail accounts (older databases were limited to 5).
ALTER TABLE contacts DROP CONSTRAINT IF EXISTS contacts_account_used_check;
ALTER TABLE contacts ADD CONSTRAINT contacts_account_used_check CHECK (account_used BETWEEN 1 AND 50);

-- Result of the latest Gmail login check, so the app can show which accounts work.
CREATE TABLE IF NOT EXISTS account_status (
    account    SMALLINT PRIMARY KEY,
    status     TEXT NOT NULL,
    detail     TEXT,
    checked_at TIMESTAMPTZ DEFAULT now()
);

-- Retry bookkeeping and the Stop flag.
ALTER TABLE contacts ADD COLUMN IF NOT EXISTS fail_count INTEGER NOT NULL DEFAULT 0;
ALTER TABLE contacts ADD COLUMN IF NOT EXISTS last_error TEXT;
ALTER TABLE batches  ADD COLUMN IF NOT EXISTS stop_requested BOOLEAN NOT NULL DEFAULT false;

-- One row per send attempt.
CREATE TABLE IF NOT EXISTS send_log (
    id          BIGSERIAL PRIMARY KEY,
    email       TEXT NOT NULL,
    account     SMALLINT,
    batch_date  DATE,
    outcome     TEXT NOT NULL CHECK (outcome IN ('attempting', 'sent', 'failed')),
    error       TEXT,
    started_at  TIMESTAMPTZ DEFAULT now(),
    finished_at TIMESTAMPTZ
);
-- A person can have only one live or successful attempt, so nobody is mailed twice.
CREATE UNIQUE INDEX IF NOT EXISTS send_log_one_live_attempt
    ON send_log (email) WHERE outcome IN ('attempting', 'sent');
"""

TABLES = ("units", "contacts", "batches", "settings", "send_log", "account_status")


def get_conn():
    return psycopg2.connect(DATABASE_URL)


@contextmanager
def connect():
    """Open a connection, commit on success, roll back on error, always close."""
    conn = get_conn()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    with connect() as conn, conn.cursor() as cur:
        cur.execute(SCHEMA)


def prepare(df: pd.DataFrame) -> pd.DataFrame:
    """Rename, type-convert and validate a cleaned DataFrame."""
    df = df.rename(columns=COLUMN_MAP)
    missing = [c for c in COLUMN_MAP.values() if c not in df.columns]
    required_missing = [HEADER_OF[c] for c in missing if c in REQUIRED_DB_COLUMNS]
    if required_missing:
        raise ValueError(f"Missing required columns: {required_missing}")
    for c in missing:  # optional columns that this sheet does not have
        df[c] = pd.NA

    df = df[list(COLUMN_MAP.values())].copy()

    num_cols = ("required_for_mail", "saleable_area")
    for c in df.columns:
        if c not in num_cols:
            df[c] = df[c].astype("string").str.strip()

    # remove ".0" left over from float conversion
    for c in ("unit_number", "customer_ref_no", "phone_numbers"):
        df[c] = df[c].str.replace(r"\.0(?=,|$)", "", regex=True)

    flag = df["required_for_mail"].astype("string").str.strip().str.upper()
    df["required_for_mail"] = flag.map({"YES": 1, "NO": 0})
    bad = flag.notna() & df["required_for_mail"].isna()
    if bad.any():
        raise ValueError(f"Required For Mail must be YES or NO, found: {sorted(flag[bad].unique())[:5]}")
    df["saleable_area"] = pd.to_numeric(df["saleable_area"], errors="coerce")

    if df["unit_number"].isna().any():
        raise ValueError("Some rows have no Unit Number.")
    if df["unit_number"].duplicated().any():
        dups = df.loc[df["unit_number"].duplicated(), "unit_number"].tolist()[:5]
        raise ValueError(f"Duplicate Unit Numbers found, e.g. {dups}")
    return df


def find_collisions(df: pd.DataFrame) -> list:
    """Unit numbers already in the database under a DIFFERENT project (loading would overwrite them)."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT unit_number, project FROM units WHERE unit_number = ANY(%s)",
                    (df["unit_number"].tolist(),))
        existing = dict(cur.fetchall())
    return [u for u, p in zip(df["unit_number"], df["project"]) if u in existing and existing[u] != p]


def upsert(df: pd.DataFrame) -> int:
    """Insert new units, update existing ones. Returns total rows in the database.

    A unit keeps the file_order it got the first time it was loaded. New units are
    numbered after the highest existing number, in the order they appear in the file.
    """
    cols = list(COLUMN_MAP.values()) + ["file_order"]
    # A blank value in a later sheet never erases something already stored (project and the
    # mail flag always follow the sheet, so flipping a project from NO to YES works).
    updates = ",".join(
        f"{c} = EXCLUDED.{c}" if c in ("project", "required_for_mail") else f"{c} = COALESCE(EXCLUDED.{c}, units.{c})"
        for c in COLUMN_MAP.values() if c != "unit_number")
    sql = (f"INSERT INTO units ({','.join(cols)}) VALUES %s "
           f"ON CONFLICT (unit_number) DO UPDATE SET {updates}, loaded_at = now()")

    def clean_val(v):
        if pd.isna(v):
            return None
        return v.item() if hasattr(v, "item") else v

    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT COALESCE(MAX(file_order), 0) FROM units")
        base = cur.fetchone()[0]
        rows = [tuple(clean_val(v) for v in r) + (base + i,)
                for i, r in enumerate(df.itertuples(index=False, name=None), start=1)]
        execute_values(cur, sql, rows, page_size=1000)
        cur.execute("SELECT COUNT(*) FROM units")
        return cur.fetchone()[0]


def check() -> None:
    print(f"Connecting to: {DB_LABEL}")
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT current_database(), current_user")
        db, user = cur.fetchone()
        print(f"Connected. Database: {db}, user: {user}")
    init_db()
    with connect() as conn, conn.cursor() as cur:
        print("Tables ready:")
        for t in TABLES:
            cur.execute(f"SELECT COUNT(*) FROM {t}")
            print(f"  {t}: {cur.fetchone()[0]} rows")


if __name__ == "__main__":
    check()