import imaplib
import email
import re
import time
from datetime import datetime, timedelta, timezone
from email.header import decode_header
from email.utils import getaddresses, parsedate_to_datetime

# CDSL emails are stamped by CDSL's server, so allow a little clock drift between
# that and this PC when deciding whether an email arrived after the OTP request.
CLOCK_SKEW = timedelta(seconds=60)


def _extract_otp(msg):
    # Body of the mail from which we need to get the OTP:
    payload = msg.get_payload(decode=True)
    if payload is None and msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain":
                payload = part.get_payload(decode=True)
                break
    if payload is None:
        return None
    body = payload.decode(errors="ignore")
    # CDSL template: "... Demat Account no. *XXXXXXXX is. : 4385"
    match = re.search(r"\bis\.?\s*:\s*(\d{4,6})", body, re.IGNORECASE)
    if not match:
        match = re.search(r"(?:OTP|One Time Password)\D{0,30}?(\d{4,6})", body, re.IGNORECASE)
    if not match:
        match = re.search(r"\b(\d{4,6})\b", body)
    return match.group(1)[0:4] if match else None


def _find_fresh_otp(mail, email_arg, after_time):
    mail.select("INBOX")
    status, data = mail.search(None, "TO", '"%s"' % email_arg)
    if status != "OK" or not data or not data[0]:
        return None
    ids = data[0].split()
    # Newest first; stop as soon as we reach an email older than the OTP request.
    for email_id in reversed(ids[-10:]):
        status, msg_data = mail.fetch(email_id, "(RFC822)")
        if status != "OK" or not msg_data or msg_data[0] is None:
            continue
        msg = email.message_from_bytes(msg_data[0][1])

        addresses = [a.strip().lower() for _, a in getaddresses([msg["To"] or ""])]
        if email_arg.strip().lower() not in addresses:
            continue

        try:
            sent_at = parsedate_to_datetime(msg["Date"])
            if sent_at.tzinfo is None:
                sent_at = sent_at.replace(tzinfo=timezone.utc)
        except Exception:
            continue
        if sent_at < after_time - CLOCK_SKEW:
            # Older than this OTP request - an earlier (expired) OTP, never use it.
            return None

        subject, encoding = decode_header(msg["Subject"] or "")[0]
        if isinstance(subject, bytes):
            subject = subject.decode(encoding if encoding is not None else "utf-8", errors="ignore")
        print("get_otp::using", subject, "sent", msg["Date"], "for", email_arg)

        otp = _extract_otp(msg)
        if otp:
            return otp
        print("get_otp::Could not find OTP in email sent", msg["Date"], "for", email_arg)
    return None


def get_otp(email_arg, after_time=None, timeout=300, poll_interval=10):
    """Wait for a CDSL OTP email sent to email_arg after after_time and return the OTP.

    Returns None if no fresh OTP email arrives within timeout seconds, so callers never
    submit an old (expired) OTP.
    """
    if after_time is None:
        after_time = datetime.now(timezone.utc)

    # Connect to the IMAP server
    mail = imaplib.IMAP4_SSL("imap.gmail.com")
    #mail.login("allclientshkg@gmail.com", "bzpsxfoczisgxqns")
    mail.login("allclientshkg@gmail.com", "xiuvgeiwybdtazgk")
    try:
        deadline = time.time() + timeout
        while True:
            otp = _find_fresh_otp(mail, email_arg, after_time)
            if otp:
                print("OTP:", otp, "for", email_arg)
                return otp
            if time.time() >= deadline:
                print("get_otp::No fresh OTP email received within", timeout, "seconds for", email_arg)
                return None
            time.sleep(poll_interval)
    finally:
        # Logout and close the connection
        try:
            mail.logout()
        except Exception:
            pass
