"""Sender (Neon / Postgres).

Run from the repo folder with the virtual environment active:
    python sender.py                          dry run: show today's emails, send nothing
    python sender.py --test-to you@x.com      send sample emails ONLY to your own address
    python sender.py --send --account 1       REAL run for one account (you must type YES)
    python sender.py --check-logins 1 2 3     test those logins, send nothing
    python sender.py --stop                   ask running accounts to stop after the current email
    python sender.py --clear-stop             allow sending again (Resume)

Gmail logins come from GMAIL_<n>_ADDR and GMAIL_<n>_PASS (your .env, or GitHub secrets).
"""
import argparse
import json
import os
import random
import smtplib
import ssl
import time
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

from psycopg2 import errors

from db import DB_LABEL, connect

IST = timezone(timedelta(hours=5, minutes=30))

MAX_RETRIES = 2  # a failed person is retried on later days this many times, then "gave up"
STALE_MINUTES = 30  # an attempt unfinished for this long is treated as failed (unknown outcome)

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
SENDER_NAME = "Vishal Tiwari"
ACCOUNT_WORDS = ("5.4.5", "daily", "quota", "limit", "too many")


# ---------------------------------------------------------------- email text
def ensure_settings(cur) -> None:
    for key, value in DEFAULTS.items():
        cur.execute("INSERT INTO settings (key, value) VALUES (%s, %s) ON CONFLICT (key) DO NOTHING",
                    (key, value))


def get_template(cur) -> dict:
    cur.execute("SELECT key, value FROM settings WHERE key LIKE 'email\\_%%'")
    rows = dict(cur.fetchall())
    return {k: rows.get(k, v) for k, v in DEFAULTS.items()}


def save_template(cur, subject: str, body: str, opt_out: str) -> None:
    """For the app's Email page, used in a later step."""
    for key, value in (("email_subject", subject), ("email_body", body), ("email_opt_out", opt_out)):
        cur.execute("INSERT INTO settings (key, value) VALUES (%s, %s) "
                    "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", (key, value))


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


def build_message(addr: str, to: str, subject: str, body: str) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = formataddr((SENDER_NAME, addr))
    msg["To"] = to
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=addr.split("@")[1])
    msg.set_content(body)
    return msg


# ---------------------------------------------------------------- Gmail
def _secret(name: str) -> str:
    """A secret from its own variable, or from ALL_SECRETS (a JSON copy of every GitHub secret)."""
    value = os.environ.get(name, "")
    if not value and os.environ.get("ALL_SECRETS"):
        try:
            lookup = {k.upper(): v for k, v in json.loads(os.environ["ALL_SECRETS"]).items()}
            value = str(lookup.get(name.upper()) or "")
        except ValueError:
            value = ""
    return value


def lookup_credentials(account: int) -> tuple:
    addr = _secret(f"GMAIL_{account}_ADDR").strip()
    pw = _secret(f"GMAIL_{account}_PASS").replace(" ", "")
    return addr, pw


def credentials(account: int) -> tuple:
    # A scheduled run for one account may provide GMAIL_ADDR / GMAIL_PASS directly.
    addr = os.environ.get("GMAIL_ADDR", "").strip()
    pw = os.environ.get("GMAIL_PASS", "").replace(" ", "")
    if not addr or not pw:
        addr, pw = lookup_credentials(account)
    if not addr or not pw:
        raise SystemExit(f"GMAIL_{account}_ADDR and GMAIL_{account}_PASS are not set.")
    return addr, pw


def open_smtp(addr: str, pw: str):
    smtp = smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context(), timeout=60)
    smtp.login(addr, pw)
    return smtp


def is_account_error(exc: Exception) -> bool:
    """True when the problem is with the Gmail account (login, limit, connection), not the person."""
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return False
    if isinstance(exc, smtplib.SMTPDataError) and exc.smtp_code >= 500:
        text = f"{exc.smtp_code} {exc.smtp_error!r}".lower()
        return any(w in text for w in ACCOUNT_WORDS)
    return True


def error_label(exc: Exception) -> str:
    code = getattr(exc, "smtp_code", "")
    return f"{type(exc).__name__} {code}".strip()  # never includes any secret


# ---------------------------------------------------------------- send log
def settle_stale_attempts(cur) -> int:
    """Attempts that never finished count as failures (outcome unknown)."""
    cur.execute("UPDATE send_log SET outcome = 'failed', error = 'unknown outcome', finished_at = now() "
                "WHERE outcome = 'attempting' AND started_at < now() - %s * interval '1 minute' "
                "RETURNING email", (STALE_MINUTES,))
    emails = [r[0] for r in cur.fetchall()]
    if emails:
        cur.execute("UPDATE contacts SET status = 'failed', fail_count = fail_count + 1, "
                    "last_error = 'unknown outcome', updated_at = now() "
                    "WHERE email = ANY(%s) AND status <> 'sent'", (emails,))
    return len(emails)


def failure_counts(conn) -> tuple:
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FILTER (WHERE fail_count <= %s), "
                    "COUNT(*) FILTER (WHERE fail_count > %s) FROM contacts WHERE status = 'failed'",
                    (MAX_RETRIES, MAX_RETRIES))
        return cur.fetchone()


def begin_attempt(email: str, account: int, day) -> bool:
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute("INSERT INTO send_log (email, account, batch_date, outcome) "
                        "VALUES (%s, %s, %s, 'attempting')", (email, account, day))
        return True
    except errors.UniqueViolation:  # already attempted or sent: never twice
        return False


def finish_sent(email: str) -> None:
    with connect() as conn, conn.cursor() as cur:
        cur.execute("UPDATE send_log SET outcome = 'sent', finished_at = now() "
                    "WHERE email = %s AND outcome = 'attempting'", (email,))
        cur.execute("UPDATE contacts SET status = 'sent', sent_time = now(), last_error = NULL, "
                    "updated_at = now() WHERE email = %s", (email,))


def record_failure(cur, email: str, account: int, day, error: str, counts: bool) -> None:
    cur.execute("UPDATE send_log SET outcome = 'failed', error = %s, finished_at = now() "
                "WHERE email = %s AND outcome = 'attempting'", (error, email))
    if cur.rowcount == 0:
        cur.execute("INSERT INTO send_log (email, account, batch_date, outcome, error, finished_at) "
                    "VALUES (%s, %s, %s, 'failed', %s, now())", (email, account, day, error))
    cur.execute("UPDATE contacts SET status = 'failed', fail_count = fail_count + %s, "
                "last_error = %s, updated_at = now() WHERE email = %s",
                (1 if counts else 0, error, email))


def stop_requested(day) -> bool:
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT stop_requested FROM batches WHERE batch_date = %s", (day,))
        row = cur.fetchone()
        return bool(row and row[0])


def set_stop(day, value: bool) -> None:
    with connect() as conn, conn.cursor() as cur:
        cur.execute("UPDATE batches SET stop_requested = %s WHERE batch_date = %s", (value, day))
        print("Stop flag " + ("set." if value else "cleared.") if cur.rowcount else
              "There is no batch for today.")


# ---------------------------------------------------------------- queries
ROWS_SQL = """
SELECT c.email, c.customer_name, c.projects, c.account_used, MIN(u.file_order) AS first_row
FROM contacts AS c JOIN units AS u ON lower(btrim(u.email)) = c.email
WHERE c.batch_date = %s AND c.status IN ('queued', 'failed') AND u.required_for_mail = 1
  AND NOT EXISTS (SELECT 1 FROM send_log AS s WHERE s.email = c.email
                  AND (s.batch_date = %s OR s.outcome IN ('attempting', 'sent')))
  {account}
GROUP BY c.email ORDER BY c.account_used, first_row"""


def load_batch(cur, day, account=None):
    cur.execute("SELECT picked, projects, accounts, email_subject, email_body, email_opt_out, "
                "stop_requested FROM batches WHERE batch_date = %s", (day,))
    batch = cur.fetchone()
    if not batch:
        return None, None, []
    if batch[3] is not None:
        tpl = {"email_subject": batch[3], "email_body": batch[4], "email_opt_out": batch[5] or ""}
    else:
        tpl = get_template(cur)
    # People already tried today (sent or failed) are never picked up again the same day.
    if account is None:
        cur.execute(ROWS_SQL.format(account=""), (day, day))
    else:
        cur.execute(ROWS_SQL.format(account="AND c.account_used = %s"), (day, day, account))
    return batch, tpl, cur.fetchall()


# ---------------------------------------------------------------- modes
def send_test(tpl: dict, rows: list, account: int, to: str, count: int) -> None:
    addr, pw = credentials(account)
    sample = [r for r in rows if r[3] == account][:count]
    if not sample:
        raise SystemExit(f"Account {account} has nobody in today's batch.")
    if input(f"\nSend {len(sample)} TEST emails from account {account} to {to}? Type YES: ").strip() != "YES":
        print("Cancelled. Nothing was sent.")
        return
    try:
        smtp = open_smtp(addr, pw)
        for i, (_, name, projects, _, _) in enumerate(sample, start=1):
            subject, body = render(tpl, name, projects)
            smtp.send_message(build_message(addr, to, "[TEST] " + subject, body))
            print(f"  Sent test {i} of {len(sample)}")
            time.sleep(3)
        smtp.quit()
    except smtplib.SMTPAuthenticationError:
        raise SystemExit("Gmail refused the login. Check the App Password and that 2-Step Verification is on.")
    except Exception as e:
        raise SystemExit(f"Sending failed ({type(e).__name__}). Nothing else was changed.")
    print(f"Done. Check the inbox (and spam) of {to}. No owner was emailed and no status changed.")


def save_login_status(results: list) -> None:
    """Remember the latest login check so the app can show it. Never stops the run."""
    try:
        with connect() as conn, conn.cursor() as cur:
            for n, status, detail in results:
                cur.execute("INSERT INTO account_status (account, status, detail, checked_at) "
                            "VALUES (%s, %s, %s, now()) ON CONFLICT (account) DO UPDATE SET "
                            "status = EXCLUDED.status, detail = EXCLUDED.detail, checked_at = now()",
                            (n, status, detail))
    except Exception as e:
        print(f"Note: could not save the login status ({type(e).__name__}).")


def check_logins(numbers: list) -> None:
    """Log in to each account (nothing is sent) and report which ones work."""
    working, results = [], []
    for n in numbers:
        addr, pw = lookup_credentials(n)
        if not addr or not pw:
            print(f"Account {n}: SKIPPED (no secret set)")
            results.append((n, "skipped", "no secret set"))
            continue
        try:
            open_smtp(addr, pw).quit()
            print(f"Account {n}: OK")
            working.append(n)
            results.append((n, "ok", ""))
        except Exception as e:
            print(f"Account {n}: FAILED ({error_label(e)}). It will be skipped today.")
            results.append((n, "failed", error_label(e)))
    save_login_status(results)
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a") as f:
            f.write("working_json=" + "[" + ",".join(map(str, working)) + "]\n")
            f.write("working_list=" + " ".join(map(str, working)) + "\n")
    if not working:
        raise SystemExit("No account has a working login.")
    print(f"Working accounts: {', '.join(map(str, working))}")


def run_account(account: int, day, lo: float, hi: float, assume_yes: bool) -> None:
    addr, pw = credentials(account)
    with connect() as conn, conn.cursor() as cur:
        stale = settle_stale_attempts(cur)
        batch, tpl, todo = load_batch(cur, day, account)
    if stale:
        print(f"{stale} unfinished attempts from earlier were marked as failed (outcome unknown).")
    if not batch:
        raise SystemExit("No batch is reserved for today. Run batcher.py with --commit first.")
    if batch[6]:
        raise SystemExit("A stop was requested. Run --clear-stop to resume.")
    print(f"Account {account}: {len(todo)} people to email")
    if not todo:
        return
    if not assume_yes and input(f"This sends {len(todo)} REAL emails from account {account}. "
                                "Type YES to start: ").strip() != "YES":
        print("Cancelled. Nothing was sent.")
        return

    def fail_all(rows, error):
        with connect() as conn, conn.cursor() as cur:
            for r in rows:
                record_failure(cur, r[0], account, day, error, counts=False)

    try:
        smtp = open_smtp(addr, pw)
    except Exception as e:
        fail_all(todo, f"account error: login {error_label(e)}")
        print(f"WARNING: account {account} could not log in ({error_label(e)}). "
              f"{len(todo)} people were marked failed and will be retried on a later day.")
        raise SystemExit(2)

    sent = failed = stopped = 0
    account_error = None
    for i, (email, name, projects, _, _) in enumerate(todo, start=1):
        if stop_requested(day):
            stopped = len(todo) - i + 1
            print(f"Stop requested. {stopped} people stay reserved for today.")
            break
        if not begin_attempt(email, account, day):
            print(f"  [{i}/{len(todo)}] skipped (already attempted)")
            continue
        subject, body = render(tpl, name, projects)
        try:
            try:
                smtp.noop()
            except smtplib.SMTPServerDisconnected:
                smtp = open_smtp(addr, pw)
            smtp.send_message(build_message(addr, email, subject, body))
        except Exception as e:
            label = error_label(e)
            if is_account_error(e):
                account_error = label
                with connect() as conn, conn.cursor() as cur:
                    record_failure(cur, email, account, day, f"account error: {label}", counts=False)
                fail_all(todo[i:], f"account error: {label}")
                failed += len(todo) - i + 1
                print(f"  [{i}/{len(todo)}] ACCOUNT ERROR ({label}). "
                      f"The rest of this account's people were marked failed.")
                break
            with connect() as conn, conn.cursor() as cur:
                record_failure(cur, email, account, day, label, counts=True)
            failed += 1
            print(f"  [{i}/{len(todo)}] failed ({label})")
        else:
            finish_sent(email)
            sent += 1
            print(f"  [{i}/{len(todo)}] sent")
        if i < len(todo):
            time.sleep(random.uniform(lo, hi))
    try:
        smtp.quit()
    except Exception:
        pass
    print(f"\nAccount {account}: sent {sent}, failed {failed}, left reserved {stopped}.")
    if account_error:
        raise SystemExit(2)


def main() -> None:
    ap = argparse.ArgumentParser(description="Dry run, test mode or real sending.")
    ap.add_argument("--show", type=int, default=3, help="how many full emails to print (dry run)")
    ap.add_argument("--test-to", help="send sample emails only to this address")
    ap.add_argument("--count", type=int, default=3, help="how many test emails")
    ap.add_argument("--account", type=int, default=1, help="account number")
    ap.add_argument("--send", action="store_true", help="REAL sending for --account")
    ap.add_argument("--yes", action="store_true", help="skip the YES prompt (for scheduled runs)")
    ap.add_argument("--min-pause", type=float, default=30, help="shortest pause between emails, seconds")
    ap.add_argument("--max-pause", type=float, default=90, help="longest pause between emails, seconds")
    ap.add_argument("--check-logins", nargs="+", type=int, help="test these accounts' logins, send nothing")
    ap.add_argument("--stop", action="store_true", help="ask running accounts to stop")
    ap.add_argument("--clear-stop", action="store_true", help="clear the stop request (resume)")
    args = ap.parse_args()
    if args.test_to and ("@" not in args.test_to or " " in args.test_to):
        raise SystemExit("--test-to must be a single email address.")
    if args.min_pause < 0 or args.max_pause < args.min_pause:
        raise SystemExit("Pauses must satisfy 0 <= min <= max.")

    if args.check_logins:
        check_logins(args.check_logins)
        return

    day = datetime.now(IST).date()
    print(f"Database: {DB_LABEL}")
    print(f"Today (India): {day.isoformat()}")

    if args.stop or args.clear_stop:
        set_stop(day, args.stop)
        return
    if args.send:
        run_account(args.account, day, args.min_pause, args.max_pause, args.yes)
        return

    with connect() as conn, conn.cursor() as cur:
        ensure_settings(cur)
        batch, tpl, rows = load_batch(cur, day)
        if not batch:
            tpl = get_template(cur)
    locked = bool(batch and batch[3] is not None)
    print("\nEmail text in use" + (" (locked copy from today's batch)" if locked
                                   else " (current saved text, no batch yet)"))
    print(f"  Subject: {tpl['email_subject']}")
    if not tpl["email_opt_out"].strip():
        print("  REMINDER: no opt-out line is set.")
    if not batch:
        print("\nNo batch is reserved for today. Run batcher.py with --commit first.")
        return

    print(f"\nToday's batch: {batch[0]} reserved (projects: {batch[1]}; accounts: {batch[2]})")
    print(f"Ready to send: {len(rows)}")

    if args.test_to:
        send_test(tpl, rows, args.account, args.test_to.strip(), args.count)
        return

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