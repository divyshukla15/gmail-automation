from pathlib import Path

import pandas as pd

from db import DB_PATH, ID_COLS, get_conn, init_db, prepare, upsert

# The Excel file sits next to this script.
path = Path(__file__).resolve().parent / "JAL_clean_data.xlsx"
raw = pd.read_excel(path, dtype=ID_COLS)

df = prepare(raw)      # check the data first, so a bad file never leaves an empty table
init_db()
total = upsert(df)

print("Database    :", DB_PATH)
print("Rows in file:", len(df))
print("Rows in DB  :", total)   # equal on the first load

with get_conn() as conn:
    print(pd.read_sql("SELECT * FROM units LIMIT 5", conn))
    print(pd.read_sql("SELECT project, COUNT(*) AS units FROM units GROUP BY project", conn))
    print(pd.read_sql("SELECT COUNT(*) FROM units", conn))
