"""Build the contacts table (one row per email) from the units table.

Safe to run again and again: it refreshes the grouped details of each contact
but never touches status, call outcome, notes or any other tracking column.
Save it next to db.py and run it from the repo folder with the virtual environment active.
"""
from db import DB_PATH, get_conn  # same database file as load_db.py

SCHEMA = """
CREATE TABLE IF NOT EXISTS contacts (
    email          TEXT PRIMARY KEY,
    customer_name  TEXT,
    phone_numbers  TEXT,
    projects       TEXT,
    unit_numbers   TEXT,
    unit_count     INTEGER,
    status         TEXT NOT NULL DEFAULT 'queued'
                   CHECK (status IN ('queued', 'sent', 'failed', 'bounced', 'replied', 'unsubscribed')),
    account_used   INTEGER CHECK (account_used BETWEEN 1 AND 5),
    batch_date     TEXT,
    sent_time      TEXT,
    reply_time     TEXT,
    bounce_reason  TEXT,
    call_outcome   TEXT NOT NULL DEFAULT 'not called',
    notes          TEXT,
    follow_up_date TEXT,
    created_at     TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at     TEXT DEFAULT CURRENT_TIMESTAMP
);
"""

# Only rows marked for mailing and with a real email become contacts.
ELIGIBLE = "required_for_mail = 1 AND email IS NOT NULL AND trim(email) <> ''"

FILL = f"""
INSERT INTO contacts (email, customer_name, phone_numbers, projects, unit_numbers, unit_count)
SELECT lower(trim(email)),
       MIN(customer_name),
       group_concat(DISTINCT phone_numbers),
       group_concat(DISTINCT project),
       group_concat(unit_number),
       COUNT(*)
FROM units
WHERE {ELIGIBLE}
GROUP BY lower(trim(email))
ON CONFLICT(email) DO UPDATE SET
    customer_name = excluded.customer_name,
    phone_numbers = excluded.phone_numbers,
    projects      = excluded.projects,
    unit_numbers  = excluded.unit_numbers,
    unit_count    = excluded.unit_count,
    updated_at    = CURRENT_TIMESTAMP;
"""


def main() -> None:
    print(f"Database: {DB_PATH}")
    con = get_conn()

    has_units = con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='units'").fetchone()
    if not has_units or con.execute("SELECT COUNT(*) FROM units").fetchone()[0] == 0:
        raise SystemExit("The units table is empty. Run load_db.py first, then run this again.")
    if con.execute("SELECT COUNT(*) FROM units WHERE required_for_mail = 1").fetchone()[0] == 0:
        raise SystemExit("No units are marked for mailing (Required For Mail = YES).")

    with con:
        con.execute(SCHEMA)
        con.execute(FILL)

    def one(sql: str) -> int:
        return con.execute(sql).fetchone()[0]

    units = one("SELECT COUNT(*) FROM units")
    wanted = one("SELECT COUNT(*) FROM units WHERE required_for_mail = 1")
    no_email = one("SELECT COUNT(*) FROM units WHERE required_for_mail = 1 "
                   "AND (email IS NULL OR trim(email) = '')")
    unique = one(f"SELECT COUNT(DISTINCT lower(trim(email))) FROM units WHERE {ELIGIBLE}")
    contacts = one("SELECT COUNT(*) FROM contacts")
    multi = one("SELECT COUNT(*) FROM contacts WHERE unit_count > 1")

    print(f"Units in database:               {units}")
    print(f"Units marked for mailing:        {wanted}")
    print(f"  of those, with no email:       {no_email}")
    print(f"Unique emails among the rest:    {unique}")
    print(f"Rows in contacts table:          {contacts}")
    print(f"Contacts that own several units: {multi}")
    print("OK: contacts matches unique emails." if contacts == unique
          else "CHECK: contacts and unique emails differ, send me these numbers.")
    con.close()


if __name__ == "__main__":
    main()
