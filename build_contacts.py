"""Build the contacts table (one row per email) from the units table.

Safe to run again and again: it refreshes the grouped details of each contact
but never touches status, call outcome, notes or any other tracking column.
Run from the repo folder with the virtual environment active.
"""
from db import DB_LABEL, connect

# Only rows marked for mailing and with a real email become contacts.
ELIGIBLE = "required_for_mail = 1 AND email IS NOT NULL AND btrim(email) <> ''"

FILL = f"""
WITH eligible AS (
    SELECT lower(btrim(email)) AS email, customer_name, phone_numbers,
           project, unit_number, file_order
    FROM units
    WHERE {ELIGIBLE}
), per_project AS (
    SELECT email, project, MIN(file_order) AS first_row
    FROM eligible GROUP BY email, project
), project_list AS (
    SELECT email, string_agg(project, ',' ORDER BY first_row) AS projects
    FROM per_project GROUP BY email
), grouped AS (
    SELECT email,
           MIN(customer_name) AS customer_name,
           string_agg(DISTINCT phone_numbers, ',' ORDER BY phone_numbers) AS phone_numbers,
           string_agg(unit_number, ',' ORDER BY file_order) AS unit_numbers,
           COUNT(*) AS unit_count
    FROM eligible GROUP BY email
)
INSERT INTO contacts (email, customer_name, phone_numbers, projects, unit_numbers, unit_count)
SELECT g.email, g.customer_name, g.phone_numbers, p.projects, g.unit_numbers, g.unit_count
FROM grouped AS g JOIN project_list AS p USING (email)
ON CONFLICT (email) DO UPDATE SET
    customer_name = EXCLUDED.customer_name,
    phone_numbers = EXCLUDED.phone_numbers,
    projects      = EXCLUDED.projects,
    unit_numbers  = EXCLUDED.unit_numbers,
    unit_count    = EXCLUDED.unit_count,
    updated_at    = now();
"""


def main() -> None:
    print(f"Database: {DB_LABEL}")
    with connect() as conn, conn.cursor() as cur:

        def one(sql: str) -> int:
            cur.execute(sql)
            return cur.fetchone()[0]

        if not one("SELECT to_regclass('public.units') IS NOT NULL") or one("SELECT COUNT(*) FROM units") == 0:
            raise SystemExit("The units table is empty. Run load_db.py first, then run this again.")
        if one("SELECT COUNT(*) FROM units WHERE required_for_mail = 1") == 0:
            raise SystemExit("No units are marked for mailing (Required For Mail = YES).")
        commas = one("SELECT COUNT(*) FROM units WHERE project LIKE '%,%'")
        if commas:
            raise SystemExit(f"{commas} units have a comma in the project name. "
                             "Rename those projects first, because project lists are comma-separated.")

        cur.execute(FILL)

        units = one("SELECT COUNT(*) FROM units")
        wanted = one("SELECT COUNT(*) FROM units WHERE required_for_mail = 1")
        no_email = one("SELECT COUNT(*) FROM units WHERE required_for_mail = 1 "
                       "AND (email IS NULL OR btrim(email) = '')")
        unique = one(f"SELECT COUNT(DISTINCT lower(btrim(email))) FROM units WHERE {ELIGIBLE}")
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


if __name__ == "__main__":
    main()