"""Knock-Knock: Streamlit app. All data comes from service.py (no SQL or email code here)."""
import hmac
import html
import os
from datetime import date, datetime, timezone

import streamlit as st

st.set_page_config(page_title="Knock-Knock", page_icon="🏢", layout="wide")

# Streamlit Cloud keeps settings in st.secrets; the rest of the code reads environment variables.
try:
    for _k, _v in st.secrets.items():
        if isinstance(_v, str):
            os.environ.setdefault(_k, _v)
except Exception:
    pass

import service  # noqa: E402  (imported after the secrets are copied)

# ---------------------------------------------------------------------------
# Look and feel
# ---------------------------------------------------------------------------
CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Figtree:wght@400;500;600;700;800&display=swap');
html, body, [class*="css"], .stApp { font-family: 'Figtree', sans-serif; }
.stApp { background: #F5F7FB; color: #1D2433; }
#MainMenu, footer { visibility: hidden; }
.block-container { padding-top: 5.5rem; max-width: 1200px; }
[data-testid="stAppDeployButton"], .stAppDeployButton { display: none; }
h3 { font-weight: 800; letter-spacing: -0.02em; }

[data-testid="stSidebar"] { background: #FFFFFF; border-right: 1px solid #E6EAF2; }
[data-testid="stSidebar"] [role="radiogroup"] label {
    padding: 0.6rem 0.9rem; border-radius: 14px; margin-bottom: 2px; width: 100%; }
[data-testid="stSidebar"] [role="radiogroup"] label > div:first-child { display: none; }
[data-testid="stSidebar"] [role="radiogroup"] label:hover { background: #F0F3F9; }
[data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked) { background: #E8F6F4; }
[data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked) p { font-weight: 800; }
.brand-wrap { display: flex; align-items: center; gap: 0.9rem; margin: 0.2rem 0 1.1rem; }
.brand-wrap svg { width: 3.6rem; height: 3.6rem; flex: none; }
.brand { font-size: 2.1rem; font-weight: 800; letter-spacing: -0.04em; line-height: 1; }
.brand-sub { font-size: 0.9rem; color: #5A6478; margin-top: 0.35rem; }
.brand-rule { height: 1px; background: #E6EAF2; margin-bottom: 1.2rem; }
.sample-pill { display: inline-block; margin-top: 1.5rem; padding: 0.3rem 0.9rem;
    border-radius: 999px; background: #E8E8FB; color: #34349A; font-size: 0.82rem; font-weight: 700; }

.page-title { font-size: 2.8rem; font-weight: 800; letter-spacing: -0.035em; margin: 0; line-height: 1.1; }
.page-sub { color: #5A6478; margin: 0.4rem 0 1.8rem; font-size: 1.05rem; }

.card { background: #FFFFFF; border: 1px solid #E6EAF2; border-radius: 22px; padding: 1.5rem 1.6rem; }
.card h4 { margin: 0 0 0.6rem; font-size: 1.1rem; font-weight: 800; }

.mail { background: #FFFFFF; border: 1px solid #E6EAF2; border-left: 5px solid #0E9F8E;
    border-radius: 6px 22px 22px 6px; padding: 1.4rem 1.6rem; line-height: 1.65; }
.mail .subj { font-weight: 800; font-size: 1.1rem; margin-bottom: 0.7rem; }
.mail .optout { color: #5A6478; font-size: 0.88rem; margin-top: 1rem;
    border-top: 1px dashed #CBD3E1; padding-top: 0.7rem; }

.pill { display: inline-block; padding: 0.25rem 0.9rem; border-radius: 999px;
    font-weight: 700; font-size: 0.85rem; }
.pill.ready { background: #E8E8FB; color: #34349A; }
.pill.running { background: #FFE8E3; color: #8A2A1C; }
.pill.stopped { background: #FFF0D6; color: #7A4A00; }
.pill.done { background: #DDF3F0; color: #0B6B5F; }

.bar-row { display: flex; align-items: center; gap: 1rem; margin-bottom: 0.9rem; }
.bar-row:last-child { margin-bottom: 0; }
.bar-name { width: 5.5rem; font-weight: 600; }
.bar-count { width: 3.5rem; text-align: right; color: #5A6478; font-variant-numeric: tabular-nums; }
.bar-track { flex: 1; height: 22px; border-radius: 999px; background: #E9EDF5; overflow: hidden; }
.bar-fill { height: 100%; border-radius: 999px; transition: width 0.5s ease, background 0.5s ease; }

span[data-baseweb="tag"] { background: #0E9F8E; border-radius: 999px; }
span[data-baseweb="tag"] span { color: #06201C; font-weight: 600; }

.stButton > button, .stDownloadButton > button { border-radius: 14px; font-weight: 700;
    border: 1px solid #CBD3E1; background: #FFFFFF; color: #1D2433; padding: 0.65rem 1.3rem; }
button[kind="primary"], button[data-testid="stBaseButton-primary"],
button[kind="primaryFormSubmit"], button[data-testid="stBaseButton-primaryFormSubmit"] {
    background: #1D2433; color: #FFFFFF; border: 1px solid #1D2433; }
button[kind="primary"]:hover, button[data-testid="stBaseButton-primary"]:hover {
    background: #2E3A52; color: #FFFFFF; border-color: #2E3A52; }
button:focus-visible { outline: 3px solid #0E9F8E !important; outline-offset: 2px; }
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)


def header(title: str, sub: str) -> None:
    st.markdown(f'<p class="page-title">{title}</p><p class="page-sub">{sub}</p>',
                unsafe_allow_html=True)


def bar_html(label: str, sent: int, cap: int) -> str:
    """Bar turns indigo -> coral (half way) -> teal (complete)."""
    pct = min(sent / cap, 1.0) if cap else 0
    color = "#0E9F8E" if pct >= 1 else "#FF6B57" if pct >= 0.5 else "#5B5BD6"
    return (f'<div class="bar-row"><span class="bar-name">{label}</span><div class="bar-track">'
            f'<div class="bar-fill" style="width:{max(pct * 100, 4):.0f}%;background:{color}"></div>'
            f'</div><span class="bar-count">{sent}/{cap}</span></div>')



LOGO = (
    '<svg viewBox="0 0 56 56" role="img" aria-label="Knock-Knock logo">'
    '<rect width="56" height="56" rx="16" fill="#0E9F8E"/>'
    '<path d="M16 42V27a9 9 0 0 1 18 0v15z" fill="#FFFFFF"/>'
    '<circle cx="30" cy="35" r="2" fill="#1D2433"/>'
    '<path d="M39 22q3 3 0 6M43 19q5 6 0 12" fill="none" stroke="#FFFFFF" '
    'stroke-width="2.4" stroke-linecap="round"/>'
    '</svg>'
)



def email_html(tpl: dict) -> str:
    subject, text = service.render(tpl, "Rahul Sharma", "KROWNS")
    text = html.escape(text).replace(chr(10), "<br>")
    return f'<div class="mail"><div class="subj">{html.escape(subject)}</div>{text}</div>'


def flash() -> None:
    """Show the result of the last action. The pop-up is visible wherever the page is scrolled."""
    if msg := st.session_state.pop("flash", None):
        st.toast(msg, icon="✅")
        st.success(msg)
    if msg := st.session_state.pop("flash_err", None):
        st.toast(msg, icon="⚠️")
        st.error(msg)


def job_status(workflow: str, what: str) -> None:
    run = service.last_run(workflow)
    if not run:
        return
    mins = int((datetime.now(timezone.utc) - run["created"]).total_seconds() // 60)
    when = f"{mins} min ago" if mins < 120 else run["created"].astimezone().strftime("%d %b %H:%M")
    link = f"[Open the log]({run['url']})"
    if run["status"] != "completed":
        st.info(f"{what}: running (started {when}). This table updates by itself. {link}")
    elif run["conclusion"] == "success":
        st.success(f"{what}: finished OK ({when}). {link}")
    else:
        st.error(f"{what}: {run['conclusion']} ({when}). {link} to see why.")


def accounts_panel() -> None:
    """The Gmail accounts table. It refreshes by itself every few seconds."""
    rows = service.account_status()
    shown = [r for r in rows if r[1] != "skipped"]
    if shown:
        st.dataframe([{"Account": n, "Login": {"ok": "Working", "failed": "Failed"}.get(s, s), "Detail": d or "",
                       "Last checked": t.astimezone(service.IST).strftime("%d %b %H:%M")}
                      for n, s, d, t in shown], hide_index=True, width="stretch")
        working = sum(1 for r in shown if r[1] == "ok")
        st.caption(f"{working} working, {len(shown) - working} failed, "
                   f"{len(rows) - len(shown)} slots have no secret set and are skipped.")
    else:
        st.info("No login check has run yet. Click the button below.")
    job_status("check-logins.yml", "Login check")


if hasattr(st, "fragment"):
    accounts_panel = st.fragment(run_every=8)(accounts_panel)


def act(fn, *args, ok: str) -> None:
    """Run an action, remember the result for the next screen, and redraw."""
    try:
        fn(*args)
        st.session_state["flash"] = ok
    except Exception as e:
        st.session_state["flash_err"] = str(e)
    st.session_state["confirm"] = False
    st.session_state["confirm_topup"] = False
    st.rerun()


# ---------------------------------------------------------------------------
# Screens
# ---------------------------------------------------------------------------
def progress_panel() -> None:
    b = service.batch_state()
    if b["exists"]:
        bars = "".join(bar_html(f"Account {a}", s, r) for a, r, s, f in b["per_account"])
        sent = sum(s for _, _, s, _ in b["per_account"])
        failed = sum(f for _, _, _, f in b["per_account"])
        st.markdown(f'<div class="card">{bars}</div>', unsafe_allow_html=True)
        st.caption(f"Sent {sent} · Failed {failed} · Still to send {b['remaining']}")
    waiting, gave_up = service.failed_counts()
    st.markdown(f"Failed, waiting for a retry: **{waiting}** · "
                f"Gave up after {service.MAX_RETRIES} retries: **{gave_up}**")
    run = service.last_run()
    if run:
        mins = int((datetime.now(timezone.utc) - run["created"]).total_seconds() // 60)
        when = f"{mins} min ago" if mins < 120 else run["created"].astimezone().strftime("%d %b %H:%M")
        link = f"[Open the log]({run['url']})"
        if run["status"] != "completed":
            st.info(f"Sending job: running (started {when}). {link}")
        elif run["conclusion"] == "success":
            st.success(f"Last sending job: finished OK ({when}). {link}")
        else:
            st.error(f"Last sending job: {run['conclusion']} ({when}). {link} to see why.")
    snap = (b["exists"], b.get("remaining"), b.get("stop"), b.get("starting"))
    if st.session_state.get("snap") not in (None, snap):
        st.session_state["snap"] = snap
        st.rerun()  # the state changed, so redraw the whole page
    st.session_state["snap"] = snap


if hasattr(st, "fragment"):
    progress_panel = st.fragment(run_every=10)(progress_panel)


def page_today() -> None:
    header("Today", date.today().strftime("%A, %d %B %Y"))
    flash()
    prod = service.TARGET == "prod"
    if not prod:
        st.warning("This app is connected to the DEV database, so sending is disabled here.")

    b = service.batch_state()
    starting = not b["exists"] and b["starting"]
    if b["exists"]:
        state = "done" if b["remaining"] == 0 else "stopped" if b["stop"] else "running"
    else:
        state = "running" if starting else "ready"
    labels = {"ready": "Ready to send", "running": "Starting…" if starting else "Sending now",
              "stopped": "Paused", "done": "Done for today"}

    left, right = st.columns([3, 2], gap="large")
    with left:
        if b["exists"]:
            st.markdown("**Projects in today’s batch**")
            st.write(", ".join(b["projects"]))
            chosen = b["projects"]
        else:
            options = service.list_projects()
            names = [n for n, _ in options]
            counts = dict(options)
            saved = [p for p in service.get_selected_projects() if p in names]
            chosen = st.multiselect("Projects to mail", names, default=saved, disabled=starting,
                                    format_func=lambda n: f"{n} ({counts[n]} waiting)",
                                    help="Your choice is remembered until you change it.")
            if chosen != saved:
                service.save_selected_projects(chosen)
            if not chosen:
                st.info("Select at least one project to enable sending.")
        tpl = b["email"] if b["exists"] and b["email"] else service.get_email()
        st.markdown(f'<div class="card"><h4>Email that will be sent</h4>'
                    f'<div style="font-weight:600">{html.escape(tpl["email_subject"])}</div>'
                    f'<p style="margin:0.5rem 0 0;color:#5A6478">Change the wording on the Email page.</p>'
                    f'</div>', unsafe_allow_html=True)

    with right:
        cap = b["cap"] if b["exists"] else service.get_cap()
        working = [r[0] for r in service.account_status() if r[1] == "ok"]
        if b["exists"]:
            info = f'{b["picked"]} people reserved across {len(b["accounts"])} account(s).'
        elif working:
            info = (f"Up to {cap} emails from each of the {len(working)} accounts that passed the last "
                    f"login check ({cap * len(working)} in total).")
        else:
            info = f"Up to {cap} emails from each Gmail account that can log in."
        st.markdown(f'<div class="card"><h4>Today’s batch</h4>'
                    f'<span class="pill {state}">{labels[state]}</span>'
                    f'<p style="margin:0.9rem 0 0;color:#5A6478">{info} Only one batch is allowed each day.</p></div>',
                    unsafe_allow_html=True)
        st.write("")
        if state == "done":
            st.button("Today’s batch is done", disabled=True, width="stretch")
            st.caption("The next batch opens tomorrow.")
        elif starting:
            st.button("Starting…", disabled=True, width="stretch")
            st.caption("The sending job is starting. This page updates by itself.")
        elif state == "running":
            if st.button("Stop sending", width="stretch"):
                act(service.set_stop, True, ok="Stop requested. Each account stops after its current email.")
        elif state == "stopped":
            if st.button("Resume today’s batch", type="primary", width="stretch", disabled=not prod):
                act(service.resume_batch, ok="Resuming. The sending job is starting again.")
        elif not st.session_state.get("confirm"):
            if st.button("Send today’s batch", type="primary", width="stretch",
                         disabled=not (prod and chosen)):
                st.session_state["confirm"] = True
                st.rerun()
        else:
            n_ok = sum(1 for r in service.account_status() if r[1] == "ok") or "each"
            total = f"{cap * n_ok} emails in total" if isinstance(n_ok, int) else f"{cap} per account"
            st.warning(f"Send up to **{cap} emails from each of {n_ok} working accounts** ({total}) for "
                       f"**{', '.join(chosen)}**? You cannot start another batch today.")
            if isinstance(n_ok, int) and cap * n_ok < 100:
                st.error(f"This is a SMALL batch ({cap * n_ok} emails). If you meant to send more, press "
                         "Cancel and raise the limit in Admin first.")
            c1, c2 = st.columns(2)
            if c1.button("Yes, send", type="primary", width="stretch"):
                act(service.start_batch, chosen, ok="Started. The batch appears here in a minute or two.")
            if c2.button("Cancel", width="stretch"):
                st.session_state["confirm"] = False
                st.rerun()

        if b["exists"] and prod and state in ("done", "stopped"):
            tp = service.top_up_preview()
            if tp["possible"]:
                st.write("")
                st.info(f"Today's batch started with {tp['batch_cap']} per account, but the daily limit is now "
                        f"{tp['cap']}. You can add up to {tp['extra']} more people to today's batch.")
                if not st.session_state.get("confirm_topup"):
                    if st.button("Add more to today’s batch", width="stretch"):
                        st.session_state["confirm_topup"] = True
                        st.rerun()
                else:
                    st.warning(f"Add up to {tp['extra']} people across {tp['accounts']} accounts, bringing each account "
                               f"to {tp['cap']} emails today? The same email text is used.")
                    t1, t2 = st.columns(2)
                    if t1.button("Yes, add them", type="primary", width="stretch"):
                        act(service.top_up_batch, ok="Added. The sending job is starting again.")
                    if t2.button("Cancel", key="cancel_topup", width="stretch"):
                        st.session_state["confirm_topup"] = False
                        st.rerun()

    st.write("")
    st.markdown("### Progress by account")
    progress_panel()


def page_email() -> None:
    header("Email", "Write it once. The saved email goes out until you change it.")
    flash()
    b = service.batch_state()
    locked = b["exists"]
    saved = b["email"] if locked and b["email"] else service.get_email()
    if locked:
        st.info("Today’s batch has started, so the message is locked until tomorrow.")
    left, right = st.columns(2, gap="large")
    with left:
        subject = st.text_input("Subject", value=saved["email_subject"], disabled=locked)
        body = st.text_area("Message", value=saved["email_body"], height=260, disabled=locked,
                            help="Use {name} and {project} to fill in each owner’s details.")
        opt_out = st.text_input("Opt-out line (optional)", value=saved["email_opt_out"], disabled=locked,
                                help="Added at the bottom of every email when filled in.")
        if not opt_out.strip():
            st.warning("No opt-out line is set.")
        if st.button("Save email", type="primary", disabled=locked):
            act(service.save_email, subject, body, opt_out, ok="Saved. This email goes out from the next batch.")
    with right:
        st.markdown("**Preview**")
        st.markdown(email_html({"email_subject": subject, "email_body": body, "email_opt_out": opt_out}),
                    unsafe_allow_html=True)
        st.caption("Sample name and project shown. The preview updates as you type.")


def page_soon(title: str, sub: str) -> None:
    header(title, sub)
    st.info("This screen is planned for a later step.")


def page_admin() -> None:
    header("Admin", "Settings for the owner of the system.")
    if not st.session_state.get("admin_ok"):
        secret = os.environ.get("ADMIN_PASSWORD", "")
        if not secret:
            st.error("Admin is locked because no admin password has been set up yet.")
            return
        with st.form("admin_login"):
            entered = st.text_input("Admin password", type="password")
            go = st.form_submit_button("Unlock admin", type="primary")
        if go:
            if hmac.compare_digest(entered.encode(), secret.encode()):
                st.session_state["admin_ok"] = True
                st.rerun()
            else:
                st.error("Wrong password. Try again.")
        return
    flash()
    if st.button("Lock admin"):
        st.session_state["admin_ok"] = False
        st.rerun()
    st.markdown("### Database")
    st.write(f"Connected to **{service.DB_LABEL}**")
    st.markdown("### Gmail accounts")
    accounts_panel()
    if st.button("Check Gmail logins now"):
        act(service.check_logins_now, ok="Started. The table below updates by itself in about a minute.")
    st.markdown("### Daily cap per account")
    cap = st.number_input("Emails per account per day", 1, 100, service.get_cap())
    if st.button("Save cap", type="primary"):
        act(service.set_cap, cap, ok=f"Saved. Each account sends up to {cap} emails a day.")


# ---------------------------------------------------------------------------
# Navigation
# ---------------------------------------------------------------------------
PAGES = {
    "Today": page_today,
    "Email": page_email,
    "Call list": lambda: page_soon("Call list", "People who replied will appear here."),
    "Dashboard": lambda: page_soon("Dashboard", "Sent, replies, bounces and unsubscribes."),
    "Admin": page_admin,
}

with st.sidebar:
    st.markdown(f'<div class="brand-wrap">{LOGO}<div><div class="brand">Knock-Knock</div>'
                '<div class="brand-sub">Property email outreach</div></div></div>'
                '<div class="brand-rule"></div>', unsafe_allow_html=True)
    choice = st.radio("Go to", list(PAGES), label_visibility="collapsed")
    st.markdown(f'<div class="sample-pill">Database: {service.TARGET.upper()}</div>', unsafe_allow_html=True)

PAGES[choice]()