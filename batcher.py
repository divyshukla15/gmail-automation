"""Daily batcher (Neon / Postgres).

Run from the repo folder with the virtual environment active:
    python batcher.py                                         list the projects
    python batcher.py --projects "KROWNS" --accounts 5        dry run (writes nothing)
    python batcher.py --projects "KROWNS" --accounts 5 --commit   reserve today's batch
    python batcher.py --release-today                         undo today's reservation

--commit still sends no email: it only stamps each picked person with an account and
today's date, and records the batch. One batch per date is allowed.
Failed people come back in later batches until they have used up their retries.
"""
import argparse
import os
from datetime import date, datetime, timedelta, timezone

from psycopg2 import errors
from psycopg2.extras import execute_values

from db import DB_LABEL, get_conn
from sender import MAX_RETRIES, ensure_settings, failure_counts, get_template, settle_stale_attempts

IST = timezone(timedelta(hours=5, minutes=30))  # India has no daylight saving

# Who can be picked: queued people, or failed people with retries left, who are not
# reserved for today. A person's place in the queue is the first Excel row of their flat.
ELIGIBLE = f"""
c.status IN ('queued', 'failed') AND c.fail_count <= {MAX_RETRIES}
AND (c.batch_date IS NULL OR c.batch_date < %s)
AND u.required_for_mail = 1
"""
WHERE = f"""
FROM contacts AS c
JOIN units AS u ON lower(btrim(u.email)) = c.email
WHERE {ELIGIBLE} AND u.project = ANY(%s)
"""
PICK_SQL = ("SELECT c.email, c.customer_name, c.projects, MIN(u.file_order) AS first_row "
            + WHERE + "GROUP BY c.email ORDER BY first_row, c.email LIMIT %s")
COUNT_SQL = "SELECT COUNT(DISTINCT c.email) " + WHERE
PROJECTS_SQL = f"""
SELECT u.project, COUNT(DISTINCT c.email)
FROM units AS u JOIN contacts AS c ON lower(btrim(u.email)) = c.email
WHERE {ELIGIBLE}
GROUP BY u.project ORDER BY MIN(u.file_order)
"""


def today_ist() -> date:
    return datetime.now(IST).date()


def fetch(conn, sql: str, params=()) -> list:
    with conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def todays_batch(conn, day: date):
    rows = fetch(conn, "SELECT picked, projects, accounts FROM batches WHERE batch_date = %s", (day,))
    return rows[0] if rows else None


def show_projects(rows: list, conn) -> None:
    print("Projects with people waiting (queued, or failed with retries left):")
    for name, n in rows:
        print(f"  {name}: {n}")
    waiting, gave_up = failure_counts(conn)
    print(f"\nFailed, waiting for a retry:  {waiting}")
    print(f"Gave up after {MAX_RETRIES} retries:      {gave_up}")


def commit(conn, rows: list, projects: list, accts: list, cap: int, day: date) -> None:
    assign = [(n, r[0], day) for i, n in enumerate(accts)
              for r in rows[i * cap:(i + 1) * cap]]
    try:
        with conn, conn.cursor() as cur:  # one transaction: all or nothing
            settle_stale_attempts(cur)  # old unfinished attempts become failures
            ensure_settings(cur)
            tpl = get_template(cur)  # locked copy: later edits never change this batch
            cur.execute("INSERT INTO batches (batch_date, projects, accounts, cap, picked, "
                        "email_subject, email_body, email_opt_out) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                        (day, "; ".join(projects), ",".join(map(str, accts)), cap, len(assign),
                         tpl["email_subject"], tpl["email_body"], tpl["email_opt_out"]))
            execute_values(cur, """
                UPDATE contacts AS c
                SET account_used = v.acct, batch_date = v.day, updated_at = now()
                FROM (VALUES %s) AS v(acct, email, day)
                WHERE c.email = v.email AND c.status IN ('queued', 'failed')""",
                           assign, page_size=max(len(assign), 1))
            if cur.rowcount != len(assign):
                raise RuntimeError("Some picked contacts changed while reserving. Nothing was saved.")
    except errors.UniqueViolation:
        raise SystemExit("A batch for today already exists. Only one batch is allowed per day.")


def top_up(conn, day: date, new_cap: int) -> int:
    """Add people to today's batch so each account reaches new_cap for the day. Returns how many.

    Used when a batch was started with a limit that was too small. The one-batch-a-day rule still
    holds: this changes the same batch, and nobody is picked twice. The caller commits.
    """
    with conn.cursor() as cur:
        cur.execute("SELECT projects, accounts, cap FROM batches WHERE batch_date = %s FOR UPDATE", (day,))
        row = cur.fetchone()
        if not row:
            raise RuntimeError("There is no batch for today.")
        projects = [p for p in row[0].split("; ") if p]
        accts = [int(a) for a in row[1].split(",") if a]
        cur.execute("SELECT account_used, COUNT(*) FROM contacts WHERE batch_date = %s GROUP BY 1", (day,))
        have = dict(cur.fetchall())
        need = {n: new_cap - have.get(n, 0) for n in accts if new_cap - have.get(n, 0) > 0}
        if not need:
            raise RuntimeError("Every account already has that many emails today. Nothing to add.")
        cur.execute(PICK_SQL, (day, projects, sum(need.values())))
        rows = cur.fetchall()
        if not rows:
            raise RuntimeError("Nobody else is waiting in today's projects.")
        assign, i = [], 0
        for n in accts:
            for r in rows[i:i + need.get(n, 0)]:
                assign.append((n, r[0], day))
            i += need.get(n, 0)
        execute_values(cur, """
            UPDATE contacts AS c
            SET account_used = v.acct, batch_date = v.day, updated_at = now()
            FROM (VALUES %s) AS v(acct, email, day)
            WHERE c.email = v.email AND c.status IN ('queued', 'failed')""",
                       assign, page_size=max(len(assign), 1))
        if cur.rowcount != len(assign):
            raise RuntimeError("Some picked contacts changed while adding. Nothing was saved.")
        cur.execute("UPDATE batches SET cap = %s, picked = picked + %s, stop_requested = false "
                    "WHERE batch_date = %s", (new_cap, len(assign), day))
        return len(assign)


def release_today(conn, day: date) -> None:
    if not todays_batch(conn, day):
        print("There is no batch for today, nothing to release.")
        return
    started = fetch(conn, "SELECT COUNT(*) FROM send_log WHERE batch_date = %s", (day,))[0][0]
    if started:
        raise SystemExit(f"{started} send attempts were already made for today's batch. Not releasing.")
    with conn, conn.cursor() as cur:
        cur.execute("UPDATE contacts SET account_used = NULL, batch_date = NULL, updated_at = now() "
                    "WHERE batch_date = %s AND status IN ('queued', 'failed')", (day,))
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
    ap.add_argument("--yes", action="store_true", help="skip the YES prompt (for scheduled runs)")
    ap.add_argument("--release-today", action="store_true", help="undo today's reservation")
    args = ap.parse_args()

    if args.projects:  # project names may also be separated by ";"
        args.projects = [p.strip() for a in args.projects for p in a.split(";") if p.strip()]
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

    available = fetch(conn, PROJECTS_SQL, (day,))
    if not args.projects:
        show_projects(available, conn)
        return
    unknown = [p for p in args.projects if p not in [name for name, _ in available]]
    if unknown:
        print(f"Unknown project name(s): {unknown}")
        show_projects(available, conn)
        return

    wanted = len(accts) * args.cap
    rows = fetch(conn, PICK_SQL, (day, args.projects, wanted))
    queued = fetch(conn, COUNT_SQL, (day, args.projects))[0][0]

    print(f"\nProjects: {', '.join(args.projects)}")
    print(f"Accounts: {len(accts)} x {args.cap} = {wanted} emails wanted")
    print(f"People waiting in these projects: {queued}")
    print(f"Picked for today: {len(rows)}\n")

    for i, n in enumerate(accts):
        block = rows[i * args.cap:(i + 1) * args.cap]
        print(f"Account {n}: {len(block)} contacts")
        if os.environ.get("GITHUB_ACTIONS"):  # keep owners' names out of the GitHub logs
            continue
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
        print(f"  Note: only {queued} people are waiting, so today's batch is smaller.")

    if not args.commit:
        print("\nDry run only: nothing was written to the database and no email was sent.")
        return
    if not rows:
        raise SystemExit("Nobody to reserve.")
    if not args.yes and input(f"\nReserve these {len(rows)} people for today? "
                              "Type YES to confirm: ").strip() != "YES":
        print("Cancelled. Nothing was written.")
        return
    commit(conn, rows, args.projects, accts, args.cap, day)
    print(f"Reserved {len(rows)} people for {day.isoformat()}. No email was sent.")
    conn.close()


if __name__ == "__main__":
    main()