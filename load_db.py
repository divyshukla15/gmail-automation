"""Load a cleaned Excel sheet into the units table.

    python load_db.py                      loads JAL_clean_data.xlsx (next to this script)
    python load_db.py "second sheet.xlsx"  loads another sheet

Safe to run again: units are matched by Unit Number. A unit number that already exists under a
different project stops the load, so one sheet can never overwrite another sheet's flats.
"""
import sys
from pathlib import Path

import pandas as pd

from db import DB_LABEL, ID_COLS, connect, find_collisions, init_db, prepare, upsert

path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent / "JAL_clean_data.xlsx"
headings = pd.read_excel(path, nrows=0).columns
raw = pd.read_excel(path, dtype={k: v for k, v in ID_COLS.items() if k in headings})

df = prepare(raw)      # check the data first, so a bad file never touches the database
init_db()
clashes = find_collisions(df)
if clashes:
    raise SystemExit(f"Stopped: {len(clashes)} unit numbers already exist under a different project "
                     f"(for example {clashes[:5]}). Nothing was loaded. Run check_sheet.py for details.")
total = upsert(df)

print("Database    :", DB_LABEL)
print("File        :", path.name)
print("Rows in file:", len(df))
print("Rows in DB  :", total)

with connect() as conn, conn.cursor() as cur:
    cur.execute("SELECT project, COUNT(*) FROM units GROUP BY project ORDER BY MIN(file_order)")
    print("\nUnits per project:")
    for project, n in cur.fetchall():
        print(f"   {project}: {n}")