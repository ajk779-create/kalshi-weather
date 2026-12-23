"""Weekly Gmail digest. Exits non-zero when it cannot send, so a silent week is impossible."""
import glob
import json
import os
import smtplib
import sys
from email.message import EmailMessage

HUB = "https://ajk779-create.github.io/kalshi-weather/"


def body():
    lines = ["Kalshi Brain weekly digest", ""]
    for path in sorted(glob.glob("strategies/*/summary.json")):
        with open(path) as f:
            s = json.load(f)
        lines.append(f"{s['name']} ({s['status']})")
        lines += [f"  {m['label']}: {m['value']}" for m in s["metrics"]]
        lines += [f"  Updated: {s['last_updated']}", ""]
    return "\n".join(lines + ["Paper trades only. No real money is placed.", HUB])


def main():
    user, password = os.environ.get("GMAIL_USER"), os.environ.get("GMAIL_APP_PASSWORD")
    if "--print" in sys.argv:
        print(body())
        return 0
    if not (user and password):
        print("GMAIL_USER and GMAIL_APP_PASSWORD are not set in the repository's Actions secrets.")
        return 1
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = "Kalshi Brain weekly digest", user, user
    msg.set_content(body())
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as s:
        s.login(user, password)
        s.send_message(msg)
    print("Digest sent.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
