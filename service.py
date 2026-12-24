"""Everything the Streamlit app needs from the database and GitHub.

The app (app.py) imports only this file: no SQL and no email code lives in the UI.
"""
import json
import os
import threading
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from psycopg2 import InterfaceError, OperationalError, pool

import batcher as _batcher
from batcher import PROJECTS_SQL
from db import DATABASE_URL, DB_LABEL, TARGET
from sender import MAX_RETRIES, ensure_settings, failure_counts, get_template, render, save_template

IST = timezone(timedelta(hours=5, minutes=30))
START_WINDOW = timedelta(minutes=3)  # how long the app waits for a started job to reserve the batch
MAX_ACCOUNTS = int(os.environ.get("MAX_ACCOUNTS", "15"))
ALL_ACCOUNTS = list(range(1, MAX_ACCOUNTS + 1))  # accounts without a working login are skipped by the job

__all__ = ["DB_LABEL", "TARGET", "MAX_RETRIES", "render"]


def today():
    return datetime.now(IST).date()


# ------------------------------------------------------------ connections
# The app asks the database many small questions on every redraw. Opening a new connection
# for each one is slow, so open connections are kept and reused.
_pool = None
_lock = threading.Lock()
_last_used = {}
IDLE_PING_SECONDS = 20  # after this much idle time, check a connection is still alive


def _get_pool():
    global _pool
    with _lock:
        if _pool is None:
            _pool = pool.ThreadedConnectionPool(1, 6, DATABASE_URL, connect_timeout=15)
        return _pool


def _checkout():
    p = _get_pool()
    for attempt in range(3):
        conn = p.getconn()
        try:
            if time.time() - _last_used.get(id(conn), 0) > IDLE_PING_SECONDS:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1")
                conn.rollback()
            return p, conn
        except (OperationalError, InterfaceError):  # the connection went stale: drop it, try another
            p.putconn(conn, close=True)
            _last_used.pop(id(conn), None)
    raise RuntimeError("Could not reach the database. Try again in a moment.")


@contextmanager
def connect():
    p, conn = _checkout()
    try:
        yield conn
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        raise
    finally:
        _last_used[id(conn)] = time.time()
        p.putconn(conn, close=bool(conn.closed))


# ------------------------------------------------------------ settings
def get_setting(key: str, default: str = "") -> str:
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT value FROM settings WHERE key = %s", (key,))
        row = cur.fetchone()
        return row[0] if row else default


def set_setting(key: str, value: str) -> None:
    with connect() as conn, conn.cursor() as cur:
        cur.execute("INSERT INTO settings (key, value) VALUES (%s, %s) "
                    "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", (key, value))


def get_cap() -> int:
    return int(get_setting("daily_cap", "40"))


def set_cap(n: int) -> None:
    set_setting("daily_cap", str(int(n)))


def get_selected_projects() -> list:
    return [p for p in get_setting("selected_projects").split(";") if p]


def save_selected_projects(projects: list) -> None:
    set_setting("selected_projects", ";".join(projects))


# ------------------------------------------------------------ email text
def get_email() -> dict:
    with connect() as conn, conn.cursor() as cur:
        ensure_settings(cur)
        return get_template(cur)


def save_email(subject: str, body: str, opt_out: str) -> None:
    if batch_state()["exists"]:
        raise RuntimeError("Today's batch has started, so the message is locked until tomorrow.")
    with connect() as conn, conn.cursor() as cur:
        save_template(cur, subject, body, opt_out)


# ------------------------------------------------------------ today's batch
def list_projects() -> list:
    with connect() as conn, conn.cursor() as cur:
        cur.execute(PROJECTS_SQL, (today(),))
        return cur.fetchall()


def failed_counts() -> tuple:
    with connect() as conn:
        return failure_counts(conn)


def batch_state() -> dict:
    day = today()
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT picked, projects, accounts, cap, email_subject, email_body, email_opt_out, "
                    "stop_requested FROM batches WHERE batch_date = %s", (day,))
        b = cur.fetchone()
        if not b:
            cur.execute("SELECT value FROM settings WHERE key = 'send_requested_at'")
            row = cur.fetchone()
            starting = False
            if row and row[0]:
                asked = datetime.fromisoformat(row[0])
                starting = datetime.now(IST) - asked < START_WINDOW
                if starting:
                    run = last_run()
                    if run and run["created"] >= asked - timedelta(seconds=30) \
                            and run["conclusion"] in ("failure", "cancelled", "timed_out"):
                        starting = False  # the job already failed: show that instead of waiting
            return {"exists": False, "starting": starting}
        cur.execute("""
            SELECT c.account_used,
                   COUNT(*),
                   COUNT(*) FILTER (WHERE EXISTS (SELECT 1 FROM send_log s WHERE s.email = c.email
                                    AND s.batch_date = %s AND s.outcome = 'sent')),
                   COUNT(*) FILTER (WHERE EXISTS (SELECT 1 FROM send_log s WHERE s.email = c.email
                                    AND s.batch_date = %s AND s.outcome = 'failed'))
            FROM contacts AS c WHERE c.batch_date = %s AND c.account_used IS NOT NULL
            GROUP BY c.account_used ORDER BY c.account_used""", (day, day, day))
        per_account = cur.fetchall()
    remaining = sum(r - s - f for _, r, s, f in per_account)
    locked = {"email_subject": b[4], "email_body": b[5], "email_opt_out": b[6] or ""} if b[4] is not None else None
    return {"exists": True, "picked": b[0], "projects": [p for p in b[1].split("; ") if p],
            "accounts": [int(a) for a in b[2].split(",") if a], "cap": b[3], "stop": b[7],
            "per_account": per_account, "remaining": remaining, "email": locked}


def set_stop(value: bool) -> None:
    with connect() as conn, conn.cursor() as cur:
        cur.execute("UPDATE batches SET stop_requested = %s WHERE batch_date = %s", (value, today()))


# ------------------------------------------------------------ the sending job's status on GitHub
def last_run(workflow: str = "send.yml"):
    """The newest run of a workflow as GitHub reports it, or None if it cannot be read."""
    token = os.environ.get("GH_DISPATCH_TOKEN", "").strip()
    repo = os.environ.get("GH_REPO", "").strip()
    if not token or not repo:
        return None
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/actions/workflows/{workflow}/runs?per_page=1",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                 "X-GitHub-Api-Version": "2022-11-28"})
    try:
        runs = json.load(urllib.request.urlopen(req, timeout=10)).get("workflow_runs") or []
    except Exception:
        return None
    if not runs:
        return None
    r = runs[0]
    created = datetime.fromisoformat(r["created_at"].replace("Z", "+00:00"))
    return {"status": r["status"], "conclusion": r["conclusion"], "url": r["html_url"], "created": created}


# ------------------------------------------------------------ starting the sending job
def _dispatch_workflow(workflow: str, inputs: dict) -> None:
    token = os.environ.get("GH_DISPATCH_TOKEN", "").strip()
    repo = os.environ.get("GH_REPO", "").strip()
    if not token or not repo:
        raise RuntimeError("GH_DISPATCH_TOKEN and GH_REPO are not set.")
    body = {"ref": os.environ.get("GH_REF", "main"), "inputs": inputs}
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/actions/workflows/{workflow}/dispatches",
        data=json.dumps(body).encode(), method="POST",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                 "X-GitHub-Api-Version": "2022-11-28", "Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=20)
    except urllib.error.HTTPError as e:  # the token is never included in this message
        raise RuntimeError(f"GitHub refused the request (error {e.code}). Check the token and repository name.")
    except urllib.error.URLError:
        raise RuntimeError("Could not reach GitHub. Try again in a moment.")


def _dispatch(projects: list, accounts: list, cap: int) -> None:
    _dispatch_workflow("send.yml", {"projects": ";".join(projects), "accounts": " ".join(map(str, accounts)),
                                    "cap": str(cap), "min_pause": "30", "max_pause": "90",
                                    "send_for_real": "true"})


def check_logins_now() -> None:
    """Admin button: test every Gmail login on GitHub (sends nothing) and record the result."""
    _dispatch_workflow("check-logins.yml", {"accounts": " ".join(map(str, ALL_ACCOUNTS))})


def account_status() -> list:
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT account, status, detail, checked_at FROM account_status ORDER BY account")
            return cur.fetchall()
    except Exception:
        return []


def start_batch(projects: list) -> None:
    """The Send button. Only for the production database."""
    if TARGET != "prod":
        raise RuntimeError("Sending is disabled on the dev database.")
    if batch_state()["exists"]:
        raise RuntimeError("Today's batch already exists. Only one batch is allowed per day.")
    if not projects:
        raise RuntimeError("Select at least one project.")
    _dispatch(projects, ALL_ACCOUNTS, get_cap())
    set_setting("send_requested_at", datetime.now(IST).isoformat(timespec="seconds"))


def top_up_preview() -> dict:
    """How many people could be added to today's batch if the limit were applied now."""
    b = batch_state()
    cap = get_cap()
    if not b["exists"] or cap <= b["cap"]:
        return {"possible": False, "cap": cap}
    have = {a: r for a, r, s, f in b["per_account"]}
    extra = sum(max(cap - have.get(n, 0), 0) for n in b["accounts"])
    return {"possible": extra > 0, "cap": cap, "batch_cap": b["cap"], "extra": extra, "accounts": len(b["accounts"])}


def top_up_batch() -> int:
    """Raise today's batch to the current daily limit, then start the sending job again."""
    if TARGET != "prod":
        raise RuntimeError("Sending is disabled on the dev database.")
    b = batch_state()
    if not b["exists"]:
        raise RuntimeError("There is no batch for today.")
    cap = get_cap()
    if cap <= b["cap"]:
        raise RuntimeError(f"The daily limit ({cap}) is not higher than today's batch ({b['cap']}). Raise it in Admin first.")
    with connect() as conn:
        added = _batcher.top_up(conn, today(), cap)
    _dispatch(b["projects"], b["accounts"], cap)
    return added


def resume_batch() -> None:
    b = batch_state()
    if not b["exists"]:
        raise RuntimeError("There is no batch to resume.")
    set_stop(False)
    _dispatch(b["projects"], b["accounts"], b["cap"])