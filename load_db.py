from pathlib import Path

import pandas as pd

from db import DB_LABEL, ID_COLS, connect, init_db, prepare, upsert

# The Excel file sits next to this script.
path = Path(__file__).resolve().parent / "JAL_clean_data.xlsx"
raw = pd.read_excel(path, dtype=ID_COLS)

df = prepare(raw)      # check the data first, so a bad file never touches the database
init_db()
total = upsert(df)

print("Database    :", DB_LABEL)
print("Rows in file:", len(df))
print("Rows in DB  :", total)   # equal on the first load

with connect() as conn, conn.cursor() as cur:
    cur.execute("SELECT unit_number, file_order, project, required_for_mail "
                "FROM units ORDER BY file_order LIMIT 5")
    print("\nFirst 5 units in Excel order:")
    for row in cur.fetchall():
        print("  ", row)

    cur.execute("SELECT project, COUNT(*) FROM units GROUP BY project ORDER BY MIN(file_order)")
    print("\nUnits per project:")
    for project, n in cur.fetchall():
        print(f"   {project}: {n}")