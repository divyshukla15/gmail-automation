"""Knock-Knock: Streamlit UI.

All data comes from the functions in the TEMPORARY DATA LAYER below.
Later, those functions are replaced by calls into core/service.py (same names),
so this UI file never needs SQL or email code.
"""
import hmac
import html
import io
from datetime import date

import pandas as pd
import streamlit as st

st.set_page_config(page_title="Knock-Knock", page_icon="🏢", layout="wide")

# ---------------------------------------------------------------------------
# Look and feel
# ---------------------------------------------------------------------------
CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Figtree:wght@400;500;600;700;800&display=swap');
html, body, [class*="css"], .stApp { font-family: 'Figtree', sans-serif; }
.stApp { background: #F5F7FB; color: #1D2433; }
#MainMenu, footer { visibility: hidden; }
.block-container { padding-top: 2.2rem; max-width: 1200px; }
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


def render_email(subject: str, body: str, name: str, prop: str) -> str:
    text = body.replace("{name}", name).replace("{property}", prop)
    text = html.escape(text).replace(chr(10), "<br>")
    return (f'<div class="mail"><div class="subj">{html.escape(subject)}</div>{text}'
            f'<div class="optout">{html.escape(OPT_OUT)}</div></div>')


# ---------------------------------------------------------------------------
# TEMPORARY DATA LAYER (sample data, replaced by core/service.py later)
# ---------------------------------------------------------------------------
ACCOUNTS = [1, 2, 3, 4, 5]
OUTCOMES = ["not called", "called", "interested", "not interested", "call back", "wrong number"]
PROPERTIES = ["Skyline Heights", "Green Court", "Riverside Residency"]
OPT_OUT = "Do not want these emails? Reply STOP and we will remove you right away."


def _init_state() -> None:
    ss = st.session_state
    ss.setdefault("sent", {a: 0 for a in ACCOUNTS})
    ss.setdefault("running", False)
    ss.setdefault("started_on", None)
    ss.setdefault("confirm", False)
    ss.setdefault("cap", 40)
    ss.setdefault("props", [])
    ss.setdefault("email", {
        "subject": "A home update on {property}",
        "body": ("Hello {name},\n\nYou are one of the owners at {property}, and we have a short "
                 "update on the project that we think you will want to see.\n\n"
                 "If you would like a call to talk it through, just reply to this email."),
    })
    if "calls" not in ss:
        n = 12
        ss["calls"] = pd.DataFrame({
            "name": ["Amit Verma", "Neha Singh", "Rohit Mehra", "Pooja Nair", "Sanjay Rao",
                     "Kavita Joshi", "Manish Arora", "Divya Kapoor", "Vikas Gupta",
                     "Anita Desai", "Rahul Bansal", "Sunita Iyer"],
            "email": [f"owner{i}@example.com" for i in range(n)],
            "phone": [f"98{i:02d}1234{i:02d}" for i in range(n)],
            "property": [PROPERTIES[i % 3] for i in range(n)],
            "account": [ACCOUNTS[i % 5] for i in range(n)],
            "replied_on": [f"{20 - i // 2} Nov" for i in range(n)],
            "snippet": ["Please call me, interested in a 2BHK."] * 4
                       + ["What is the possession date?"] * 4
                       + ["Can you share the price list?"] * 4,
            "outcome": ["not called"] * n,
            "notes": [""] * n,
            "follow_up": pd.to_datetime(pd.Series([None] * n)),
        })


def get_properties() -> list:
    return PROPERTIES


def get_selected_properties() -> list:
    return list(st.session_state["props"])


def save_selected_properties(props: list) -> None:
    st.session_state["props"] = list(props)


def get_email() -> dict:
    return dict(st.session_state["email"])


def save_email(subject: str, body: str) -> None:
    st.session_state["email"] = {"subject": subject, "body": body}


def get_today_status() -> dict:
    ss = st.session_state
    started = ss["started_on"] == date.today()
    if ss["running"]:  # sample only: pretend a few more emails went out
        for a in ACCOUNTS:
            ss["sent"][a] = min(ss["cap"], ss["sent"][a] + 10)
        if all(v >= ss["cap"] for v in ss["sent"].values()):
            ss["running"] = False
    complete = started and all(v >= ss["cap"] for v in ss["sent"].values())
    state = ("done" if complete else "running" if ss["running"]
             else "stopped" if started else "ready")
    return {"state": state, "sent": dict(ss["sent"]), "cap": ss["cap"], "queue": 95644}


def start_send() -> None:
    st.session_state["started_on"] = date.today()
    st.session_state["running"] = True


def stop_send() -> None:
    st.session_state["running"] = False


def get_call_list() -> pd.DataFrame:
    return st.session_state["calls"].copy()


def save_call_updates(df: pd.DataFrame) -> int:
    base = st.session_state["calls"].set_index("email")
    upd = df.set_index("email")
    cols = ["outcome", "notes", "follow_up"]
    base.loc[upd.index, cols] = upd[cols]
    st.session_state["calls"] = base.reset_index()[st.session_state["calls"].columns]
    return len(upd)


def get_account_health() -> pd.DataFrame:
    return pd.DataFrame({
        "account": ACCOUNTS,
        "login": ["OK", "Not set up", "Not set up", "Not set up", "Not set up"],
        "sent today": [0] * 5,
        "last check": ["today 06:00"] + ["never"] * 4,
    })


def get_error_log() -> pd.DataFrame:
    return pd.DataFrame({"time": ["20 Nov 06:02"], "where": ["check-accounts"],
                         "message": ["Account 2: App Password missing"]})


def export_excel() -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xl:
        get_call_list().to_excel(xl, sheet_name="call list", index=False)
    return buf.getvalue()


def get_admin_password():
    try:
        return st.secrets["admin_password"]
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Screens
# ---------------------------------------------------------------------------
def page_today() -> None:
    header("Today", date.today().strftime("%A, %d %B %Y"))
    status = get_today_status()
    state, cap = status["state"], status["cap"]
    total = len(ACCOUNTS) * cap

    left, right = st.columns([3, 2], gap="large")

    with left:
        chosen = st.multiselect("Properties to mail", get_properties(),
                                default=get_selected_properties(),
                                disabled=state != "ready",
                                help="Your choice is remembered until you change it.")
        if chosen != get_selected_properties():
            save_selected_properties(chosen)
        if not chosen:
            st.info("Select at least one property to enable sending.")
        email = get_email()
        st.markdown(
            f'<div class="card"><h4>Email that will be sent</h4>'
            f'<div style="font-weight:600">{html.escape(email["subject"])}</div>'
            f'<p style="margin:0.5rem 0 0;color:#5B6778">Change the wording on the Email page.</p>'
            f'</div>', unsafe_allow_html=True)

    with right:
        labels = {"ready": "Ready to send", "running": "Sending now",
                  "stopped": "Paused", "done": "Done for today"}
        st.markdown(
            f'<div class="card"><h4>Today’s batch</h4>'
            f'<span class="pill {state}">{labels[state]}</span>'
            f'<p style="margin:0.9rem 0 0;color:#5B6778">{len(ACCOUNTS)} accounts × {cap} emails'
            f' = {total} emails. Only one batch is allowed each day.<br>'
            f'Still in queue: {status["queue"]:,}.</p></div>', unsafe_allow_html=True)
        st.write("")
        if state == "done":
            st.button("Today’s batch is done", disabled=True, use_container_width=True)
            st.caption("The next batch opens tomorrow.")
        elif state == "running":
            if st.button("Stop sending", use_container_width=True):
                stop_send()
                st.rerun()
        elif state == "stopped":
            if st.button("Resume today’s batch", type="primary", use_container_width=True):
                start_send()
                st.rerun()
        elif not st.session_state["confirm"]:
            if st.button("Send today’s batch", type="primary", use_container_width=True,
                         disabled=not chosen):
                st.session_state["confirm"] = True
                st.rerun()
        else:
            st.warning(f"Send {total} emails for **{', '.join(chosen)}**? "
                       "You cannot start another batch today.")
            c1, c2 = st.columns(2)
            if c1.button("Yes, send", type="primary", use_container_width=True):
                start_send()
                st.session_state["confirm"] = False
                st.rerun()
            if c2.button("Cancel", use_container_width=True):
                st.session_state["confirm"] = False
                st.rerun()

    st.write("")
    st.markdown("### Progress by account")
    bars = "".join(bar_html(f"Account {a}", status["sent"][a], cap) for a in ACCOUNTS)
    st.markdown(f'<div class="card">{bars}</div>', unsafe_allow_html=True)
    st.write("")
    st.button("Refresh progress")


def page_email() -> None:
    header("Email", "Write it once. The saved email goes out until you change it.")
    saved = get_email()
    left, right = st.columns(2, gap="large")
    with left:
        subject = st.text_input("Subject", value=saved["subject"])
        body = st.text_area("Message", value=saved["body"], height=280,
                            help="Use {name} and {property} to fill in each owner’s details.")
        st.caption("The opt-out line is added to every email automatically.")
        if st.button("Save email", type="primary"):
            save_email(subject, body)
            st.success("Saved. This email goes out from the next batch.")
    with right:
        st.markdown("**Preview**")
        st.markdown(render_email(subject, body, "Rahul", "Skyline Heights"),
                    unsafe_allow_html=True)
        st.caption("Sample name and property shown. The preview updates as you type.")


def page_calls() -> None:
    header("Call list", "People who replied. Call them, then record what happened.")
    df = get_call_list()

    f1, f2, f3 = st.columns([2, 3, 3])
    prop = f1.selectbox("Property", ["All"] + get_properties())
    outcomes = f2.multiselect("Call outcome", OUTCOMES)
    search = f3.text_input("Search name, phone or email")

    if prop != "All":
        df = df[df["property"] == prop]
    if outcomes:
        df = df[df["outcome"].isin(outcomes)]
    if search:
        mask = df[["name", "phone", "email"]].apply(
            lambda col: col.str.contains(search, case=False, na=False)).any(axis=1)
        df = df[mask]

    if df.empty:
        st.info("No replies match these filters. Clear a filter to see more.")
        return

    edited = st.data_editor(
        df, hide_index=True, use_container_width=True, key="call_editor",
        disabled=["name", "email", "phone", "property", "account", "replied_on", "snippet"],
        column_config={
            "name": "Name", "email": "Email", "phone": "Phone", "property": "Property",
            "account": st.column_config.NumberColumn("Account", width="small"),
            "replied_on": st.column_config.TextColumn("Replied", width="small"),
            "snippet": st.column_config.TextColumn("What they wrote", width="large"),
            "outcome": st.column_config.SelectboxColumn("Call outcome", options=OUTCOMES),
            "notes": st.column_config.TextColumn("Notes", width="medium"),
            "follow_up": st.column_config.DateColumn("Follow up on"),
        },
    )

    b1, b2, _ = st.columns([1, 1, 4])
    if b1.button("Save changes", type="primary"):
        st.success(f"Saved {save_call_updates(edited)} rows.")
    b2.download_button("Download Excel", export_excel(), file_name="knock_knock_latest.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


def page_dashboard() -> None:
    header("Dashboard", "Sent, replies, bounces and unsubscribes will appear here.")
    st.info("The dashboard is planned for a later phase.")


def page_admin() -> None:
    header("Admin", "Account health and settings.")
    if not st.session_state.get("admin_ok"):
        secret = get_admin_password()
        if not secret:
            st.error("Admin is locked because no admin password has been set up yet.")
            return
        with st.form("admin_login"):
            entered = st.text_input("Admin password", type="password")
            go = st.form_submit_button("Unlock admin", type="primary")
        if go:
            if hmac.compare_digest(entered.encode(), str(secret).encode()):
                st.session_state["admin_ok"] = True
                st.rerun()
            else:
                st.error("Wrong password. Try again.")
        return

    if st.button("Lock admin"):
        st.session_state["admin_ok"] = False
        st.rerun()

    st.markdown("### Account health")
    st.dataframe(get_account_health(), hide_index=True, use_container_width=True)

    c1, c2 = st.columns(2)
    with c1:
        st.markdown("### Daily cap per account")
        st.session_state["cap"] = st.number_input(
            "Emails per account per day", 1, 100, st.session_state["cap"])
    with c2:
        st.markdown("### Last tracker run")
        st.metric("Replies and bounces checked", "today 06:05")

    st.markdown("### Error log")
    st.dataframe(get_error_log(), hide_index=True, use_container_width=True)


# ---------------------------------------------------------------------------
# Navigation
# ---------------------------------------------------------------------------
_init_state()
PAGES = {"Today": page_today, "Email": page_email, "Call list": page_calls,
         "Dashboard": page_dashboard, "Admin": page_admin}

LOGO = (
    '<svg viewBox="0 0 56 56" role="img" aria-label="Knock-Knock logo">'
    '<rect width="56" height="56" rx="16" fill="#0E9F8E"/>'
    '<path d="M16 42V27a9 9 0 0 1 18 0v15z" fill="#FFFFFF"/>'
    '<circle cx="30" cy="35" r="2" fill="#1D2433"/>'
    '<path d="M39 22q3 3 0 6M43 19q5 6 0 12" fill="none" stroke="#FFFFFF" '
    'stroke-width="2.4" stroke-linecap="round"/>'
    '</svg>'
)

with st.sidebar:
    st.markdown(f'<div class="brand-wrap">{LOGO}<div><div class="brand">Knock-Knock</div>'
                '<div class="brand-sub">Property email outreach</div></div></div>'
                '<div class="brand-rule"></div>', unsafe_allow_html=True)
    choice = st.radio("Go to", list(PAGES), label_visibility="collapsed")
    st.markdown('<div class="sample-pill">Showing sample data</div>', unsafe_allow_html=True)

PAGES[choice]()