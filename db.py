import sqlite3
from pathlib import Path

import pandas as pd

# Always next to this file, whichever folder you run from.
DB_PATH = Path(__file__).resolve().parent / "clean.db"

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

SCHEMA = """
CREATE TABLE IF NOT EXISTS units (
    unit_number             TEXT PRIMARY KEY,
    required_for_mail       INTEGER CHECK (required_for_mail IN (0, 1)),
    project                 TEXT,
    product_name            TEXT,
    tower_code              TEXT,
    saleable_area           REAL,
    unit_type               TEXT,
    customer_ref_no         TEXT,
    customer_name           TEXT,
    corresponding_address   TEXT,
    email                   TEXT,
    unit_status_description TEXT,
    phone_numbers           TEXT,
    loaded_at               TEXT DEFAULT CURRENT_TIMESTAMP
);
"""


def get_conn():
    return sqlite3.connect(DB_PATH)


def init_db():
    with get_conn() as conn:
        conn.execute(SCHEMA)


def prepare(df: pd.DataFrame) -> pd.DataFrame:
    """Rename, type-convert and validate a cleaned DataFrame."""
    df = df.rename(columns=COLUMN_MAP)
    missing = [c for c in COLUMN_MAP.values() if c not in df.columns]
    if missing:
        raise ValueError(f"Missing columns: {missing}")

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


def upsert(df: pd.DataFrame) -> int:
    """Insert new units, update existing ones. Returns total rows in DB."""
    cols = list(COLUMN_MAP.values())
    placeholders = ",".join("?" * len(cols))
    updates = ",".join(f"{c}=excluded.{c}" for c in cols if c != "unit_number")
    sql = (
        f"INSERT INTO units ({','.join(cols)}) VALUES ({placeholders}) "
        f"ON CONFLICT(unit_number) DO UPDATE SET {updates}, "
        f"loaded_at=CURRENT_TIMESTAMP"
    )

    def clean_val(v):
        if pd.isna(v):
            return None
        return v.item() if hasattr(v, "item") else v

    rows = [tuple(clean_val(v) for v in r)
            for r in df.itertuples(index=False, name=None)]

    with get_conn() as conn:
        conn.executemany(sql, rows)
        return conn.execute("SELECT COUNT(*) FROM units").fetchone()[0]