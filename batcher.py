"""Daily batcher (Neon / Postgres).

Run from the repo folder with the virtual environment active:
    python batcher.py                                         list the projects
    python batcher.py --projects "KROWNS" --accounts 5        dry run (writes nothing)
    python batcher.py --projects "KROWNS" --accounts 5 --commit   reserve today's batch
    python batcher.py --release-today                         undo today's reservation

--commit still sends no email: it only stamps each picked person with an account and
today's date, and records the batch. One batch per date is allowed.
"""
import argparse
from datetime import date, datetime, timedelta, timezone

from psycopg2 import errors
from psycopg2.extras import execute_values

from db import DB_LABEL, get_conn

IST = timezone(timedelta(hours=5, minutes=30))  # India has no daylight saving


def today_ist() -> date:
    return datetime.now(IST).date()


# Queued people, not reserved for today, with a flat in the chosen projects.
# A person's place in the queue is the first Excel row of their flat there.
WHERE = """
FROM contacts AS c
JOIN units AS u ON lower(btrim(u.email)) = c.email
WHERE c.status = 'queued'
  AND (c.batch_date IS NULL OR c.batch_date < %s)
  AND u.required_for_mail = 1
  AND u.project = ANY(%s)
"""
PICK_SQL = ("SELECT c.email, c.customer_name, c.projects, MIN(u.file_order) AS first_row "
            + WHERE + "GROUP BY c.email ORDER BY first_row, c.email LIMIT %s")
COUNT_SQL = "SELECT COUNT(DISTINCT c.email) " + WHERE


def fetch(conn, sql: str, params=()) -> list:
    with conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def todays_batch(conn, day: date):
    rows = fetch(conn, "SELECT picked, projects, accounts FROM batches WHERE batch_date = %s", (day,))
    return rows[0] if rows else None


def project_counts(conn, day: date) -> list:
    return fetch(conn, """
        SELECT u.project, COUNT(DISTINCT c.email)
        FROM units AS u JOIN contacts AS c ON lower(btrim(u.email)) = c.email
        WHERE c.status = 'queued' AND (c.batch_date IS NULL OR c.batch_date < %s)
          AND u.required_for_mail = 1
        GROUP BY u.project ORDER BY MIN(u.file_order)""", (day,))


def show_projects(rows: list) -> None:
    print("Projects with queued contacts:")
    for name, n in rows:
        print(f"  {name}: {n}")


def commit(conn, rows: list, projects: list, accts: list, cap: int, day: date) -> None:
    assign = [(n, r[0], day) for i, n in enumerate(accts)
              for r in rows[i * cap:(i + 1) * cap]]
    try:
        with conn, conn.cursor() as cur:  # one transaction: all or nothing
            cur.execute("INSERT INTO batches (batch_date, projects, accounts, cap, picked) "
                        "VALUES (%s, %s, %s, %s, %s)",
                        (day, "; ".join(projects), ",".join(map(str, accts)), cap, len(assign)))
            execute_values(cur, """
                UPDATE contacts AS c
                SET account_used = v.acct, batch_date = v.day, updated_at = now()
                FROM (VALUES %s) AS v(acct, email, day)
                WHERE c.email = v.email AND c.status = 'queued'""",
                           assign, page_size=max(len(assign), 1))
            if cur.rowcount != len(assign):
                raise RuntimeError("Some picked contacts changed while reserving. Nothing was saved.")
    except errors.UniqueViolation:
        raise SystemExit("A batch for today already exists. Only one batch is allowed per day.")


def release_today(conn, day: date) -> None:
    if not todays_batch(conn, day):
        print("There is no batch for today, nothing to release.")
        return
    started = fetch(conn, "SELECT COUNT(*) FROM contacts WHERE batch_date = %s AND status <> 'queued'",
                    (day,))[0][0]
    if started:
        raise SystemExit(f"{started} people from today's batch already have a result "
                         "(sent, failed and so on). Not releasing.")
    with conn, conn.cursor() as cur:
        cur.execute("UPDATE contacts SET account_used = NULL, batch_date = NULL, updated_at = now() "
                    "WHERE batch_date = %s AND status = 'queued'", (day,))
        n = cur.rowcount
        cur.execute("DELETE FROM batches WHERE batch_date = %s", (day,))
    print(f"Released {n} people and removed today's batch record.")


def main() -> None:
    ap = argparse.ArgumentParser(description="Show or reserve today's batch. Sends nothing.")
    ap.add_argument("--projects", nargs="+", help="project name(s), in quotes if they have spaces")
    ap.add_argument("--accounts", type=int, default=1, help="use accounts 1 to N")
    ap.add_argument("--only", nargs="+", type=int, help="use exactly these account numbers")
    ap.add_argument("--cap", type=int, default=40, help="emails per account today")
    ap.add_argument("--commit", action="store_true", help="reserve the batch in the database")
    ap.add_argument("--release-today", action="store_true", help="undo today's reservation")
    args = ap.parse_args()

    accts = args.only or list(range(1, args.accounts + 1))
    if not accts or args.cap < 1 or any(a < 1 for a in accts):
        raise SystemExit("Account numbers and --cap must be 1 or more.")

    conn = get_conn()
    day = today_ist()
    print(f"Database: {DB_LABEL}")
    print(f"Today (India): {day.isoformat()}")

    if args.release_today:
        release_today(conn, day)
        return

    existing = todays_batch(conn, day)
    if existing:
        print(f"\nToday's batch already exists: {existing[0]} people reserved "
              f"(projects: {existing[1]}; accounts: {existing[2]}).")
        print("Only one batch is allowed per day.")
        return

    available = project_counts(conn, day)
    if not args.projects:
        show_projects(available)
        return
    unknown = [p for p in args.projects if p not in [name for name, _ in available]]
    if unknown:
        print(f"Unknown project name(s): {unknown}")
        show_projects(available)
        return

    wanted = len(accts) * args.cap
    rows = fetch(conn, PICK_SQL, (day, args.projects, wanted))
    queued = fetch(conn, COUNT_SQL, (day, args.projects))[0][0]

    print(f"\nProjects: {', '.join(args.projects)}")
    print(f"Accounts: {len(accts)} x {args.cap} = {wanted} emails wanted")
    print(f"Queued contacts in these projects: {queued}")
    print(f"Picked for today: {len(rows)}\n")

    for i, n in enumerate(accts):
        block = rows[i * args.cap:(i + 1) * args.cap]
        print(f"Account {n}: {len(block)} contacts")
        for email, name, projects, _ in block[:3]:
            print(f"    {name} | {email} | {projects}")
        if len(block) > 3:
            print(f"    ... and {len(block) - 3} more")

    print("\nChecks")
    print("  No person picked twice:       ",
          "OK" if len({r[0] for r in rows}) == len(rows) else "FAIL")
    print("  Count is as expected:         ",
          "OK" if len(rows) == min(wanted, queued) else "FAIL")
    if len(rows) < wanted:
        print(f"  Note: only {queued} queued contacts are left, so today's batch is smaller.")

    if not args.commit:
        print("\nDry run only: nothing was written to the database and no email was sent.")
        return
    if not rows:
        raise SystemExit("Nobody to reserve.")
    if input(f"\nReserve these {len(rows)} people for today? Type YES to confirm: ").strip() != "YES":
        print("Cancelled. Nothing was written.")
        return
    commit(conn, rows, args.projects, accts, args.cap, day)
    print(f"Reserved {len(rows)} people for {day.isoformat()}. No email was sent.")
    conn.close()


if __name__ == "__main__":
    main()