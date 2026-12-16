"""Read-only check of a cleaned sheet BEFORE loading it. Loads and changes nothing.

    python check_sheet.py "second sheet.xlsx"

For real numbers about people already emailed, check against production first:
    $env:DB_TARGET = "prod"; python check_sheet.py "second sheet.xlsx"
"""
import re
import sys
from pathlib import Path

import pandas as pd

from db import (COLUMN_MAP, DB_LABEL, HEADER_OF, ID_COLS, REQUIRED_DB_COLUMNS, connect,
                find_collisions, prepare)

if len(sys.argv) < 2:
    raise SystemExit('Usage: python check_sheet.py "sheet.xlsx"')
path = Path(sys.argv[1])
print(f"Database: {DB_LABEL}\nFile:     {path.name}\n")

headings = list(pd.read_excel(path, nrows=0).columns)
required = [HEADER_OF[c] for c in REQUIRED_DB_COLUMNS]
optional = [h for h in COLUMN_MAP if h not in required]
print("Columns")
print("  Required, missing:   ", [h for h in required if h not in headings] or "none")
print("  Optional, missing:   ", [h for h in optional if h not in headings] or "none")
print("  Extra, will be ignored:", [h for h in headings if h not in COLUMN_MAP] or "none")
if any(h not in headings for h in required):
    raise SystemExit("\nDo not load yet: a required column is missing.")

raw = pd.read_excel(path, dtype={k: v for k, v in ID_COLS.items() if k in headings})
try:
    df = prepare(raw)
except ValueError as e:
    raise SystemExit(f"\nDo not load yet: {e}")

norm = df["email"].str.lower().str.strip()
has_email = norm.notna() & (norm != "")
mail_yes = df["required_for_mail"] == 1
bad_email = has_email & ~norm.fillna("").str.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
print(f"\nRows: {len(df)}  |  marked YES: {int(mail_yes.sum())}  |  marked NO: {int((~mail_yes).sum())}")
print(f"Rows with an email: {int(has_email.sum())}  |  blank: {int((~has_email).sum())}  |  "
      f"emails that look invalid: {int(bad_email.sum())}")
print(f"Unique emails among YES rows: {norm[mail_yes & has_email].nunique()}")

with connect() as conn, conn.cursor() as cur:
    cur.execute("SELECT project, COUNT(*) FROM units GROUP BY project")
    db_projects = dict(cur.fetchall())
    print("\nProjects in this sheet (flats; marked YES)")
    key = lambda n: re.sub(r"[^A-Z0-9]", "", str(n).upper())
    for p, g in df.groupby("project", sort=False):
        tag = "already in the database" if p in db_projects else "NEW"
        similar = [q for q in db_projects if q != p and key(q) == key(p)]
        note = f"   <-- looks like a spelling variant of '{similar[0]}'" if similar else ""
        print(f"  {p}: {len(g)} ({int((g['required_for_mail'] == 1).sum())} YES) [{tag}]{note}")

    clashes = find_collisions(df)
    cur.execute("SELECT unit_number FROM units WHERE unit_number = ANY(%s)", (df["unit_number"].tolist(),))
    existing = {r[0] for r in cur.fetchall()}
    print("\nUnit numbers")
    print(f"  New flats:                                {len(df) - len(existing)}")
    print(f"  Already loaded, same project (updated):   {len(existing) - len(clashes)}")
    print(f"  Already loaded, DIFFERENT project (clash): {len(clashes)}  {clashes[:5] if clashes else ''}")

    emails = list(set(norm[mail_yes & has_email]))
    cur.execute("SELECT status, COUNT(*) FROM contacts WHERE email = ANY(%s) GROUP BY status", (emails,))
    known = dict(cur.fetchall())
    print("\nPeople (unique emails, YES rows)")
    print(f"  Brand new people:                         {len(emails) - sum(known.values())}")
    print(f"  Already in the system, still waiting:     {known.get('queued', 0) + known.get('failed', 0)}")
    print(f"  Already emailed or finished (not emailed again): "
          f"{sum(v for k, v in known.items() if k not in ('queued', 'failed'))}")

print("\nVERDICT:", "Do not load yet: unit number clashes." if clashes else "Ready to load.")