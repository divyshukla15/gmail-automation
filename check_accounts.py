import os, smtplib, imaplib, ssl
from email.message import EmailMessage

TO = os.environ["TEST_RECIPIENT"]

def check(n):
    addr = os.environ.get(f"GMAIL_{n}_ADDR", "").strip()
    pw = os.environ.get(f"GMAIL_{n}_PASS", "").replace(" ", "")
    if not addr or not pw:
        return "SKIPPED (no secret set)"
    try:
        msg = EmailMessage()
        msg["From"], msg["To"] = addr, TO
        msg["Subject"] = f"Phase 0 test - account {n}"
        msg.set_content("Connection test. Please ignore.")
        with smtplib.SMTP_SSL("smtp.gmail.com", 465,
                              context=ssl.create_default_context()) as s:
            s.login(addr, pw)
            s.send_message(msg)
        with imaplib.IMAP4_SSL("imap.gmail.com") as m:
            m.login(addr, pw)
            m.select("INBOX")
        return "OK"
    except Exception as e:
        return f"FAIL ({type(e).__name__})"

for n in range(1, 6):
    print(f"Account {n}: {check(n)}")