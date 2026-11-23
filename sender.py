"""Sender, dry-run only: shows the emails that WOULD go out for today's reserved batch.

Run from the repo folder with the virtual environment active:
    python sender.py            show 3 full sample emails and a summary
    python sender.py --show 10  show 10 full sample emails

It sends nothing. The only thing it ever writes is the default email text, saved the
first time it runs, so that the app and the sender share one saved version.
"""
import argparse
from datetime import datetime, timedelta, timezone

from db import DB_PATH, get_conn

IST = timezone(timedelta(hours=5, minutes=30))

DEFAULTS = {
    "email_subject": "Buyer enquiry",
    "email_body": ("Hi {name},\n"
                   "We have a serious buyer for your property of {project}. "
                   "If you are interested in selling, please contact us.\n"
                   "Divy\n"
                   "Phone number\n"
                   "Housing Service"),
    "email_opt_out": "",  # parked for later; empty means no opt-out line is added
}
FALLBACK_NAME = "there"


def ensure_settings(con) -> None:
    with con:
        con.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)")
        con.executemany("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                        list(DEFAULTS.items()))


def get_template(con) -> dict:
    rows = dict(con.execute("SELECT key, value FROM settings WHERE key LIKE 'email_%'").fetchall())
    return {k: rows.get(k, v) for k, v in DEFAULTS.items()}


def save_template(con, subject: str, body: str, opt_out: str) -> None:
    """For the app's Email page, used in a later step."""
    with con:
        con.executemany("INSERT INTO settings (key, value) VALUES (?, ?) "
                        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                        [("email_subject", subject), ("email_body", body), ("email_opt_out", opt_out)])


def title_name(raw) -> str:
    return " ".join(str(raw or "").split()).title()


def join_projects(text: str) -> str:
    seen = []
    for p in (text or "").split(","):
        p = p.strip()
        if p and p not in seen:
            seen.append(p)
    if len(seen) <= 1:
        return "".join(seen)
    return ", ".join(seen[:-1]) + " and " + seen[-1]


def render(template: dict, name, projects: str) -> tuple:
    who = title_name(name) or FALLBACK_NAME
    fill = lambda s: s.replace("{name}", who).replace("{project}", join_projects(projects))
    body = fill(template["email_body"])
    if template["email_opt_out"].strip():
        body += "\n\n" + template["email_opt_out"].strip()
    return fill(template["email_subject"]), body


def main() -> None:
    ap = argparse.ArgumentParser(description="Dry run: show today's emails, send nothing.")
    ap.add_argument("--show", type=int, default=3, help="how many full emails to print")
    args = ap.parse_args()

    con = get_conn()
    day = datetime.now(IST).date().isoformat()
    print(f"Database: {DB_PATH}")
    print(f"Today (India): {day}")

    ensure_settings(con)
    tpl = get_template(con)
    print("\nEmail text in use")
    print(f"  Subject: {tpl['email_subject']}")
    if not tpl["email_opt_out"].strip():
        print("  REMINDER: no opt-out line is set.")

    has_batches = con.execute("SELECT 1 FROM sqlite_master WHERE name = 'batches'").fetchone()
    batch = has_batches and con.execute(
        "SELECT picked, projects, accounts FROM batches WHERE batch_date = ?", (day,)).fetchone()
    if not batch:
        print("\nNo batch is reserved for today. Run batcher.py with --commit first.")
        return

    rows = con.execute("""
        SELECT c.email, c.customer_name, c.projects, c.account_used, MIN(u.rowid) AS file_order
        FROM contacts AS c JOIN units AS u ON lower(trim(u.email)) = c.email
        WHERE c.batch_date = ? AND c.status = 'queued' AND u.required_for_mail = 1
        GROUP BY c.email ORDER BY c.account_used, file_order""", (day,)).fetchall()

    print(f"\nToday's batch: {batch[0]} reserved (projects: {batch[1]}; accounts: {batch[2]})")
    print(f"Ready to send: {len(rows)}")

    print(f"\nFirst {min(args.show, len(rows))} emails in full")
    for email, name, projects, acct, _ in rows[:args.show]:
        subject, body = render(tpl, name, projects)
        print(f"\n--- Account {acct} | To: {email}\nSubject: {subject}\n\n{body}")

    rendered = [render(tpl, r[1], r[2]) for r in rows]
    unfilled = sum(1 for s, b in rendered if "{" in s or "{" in b)
    no_name = sum(1 for r in rows if not title_name(r[1]))
    several = sum(1 for r in rows if "," in (r[2] or ""))
    print("\nChecks")
    print("  Unfilled placeholders:        ", "OK (0)" if unfilled == 0 else f"FAIL ({unfilled})")
    print(f"  People with no name:           {no_name} (greeted as '{FALLBACK_NAME}')")
    print(f"  People naming several projects: {several}")
    print("\nDry run only: no email was sent.")


if __name__ == "__main__":
    main()