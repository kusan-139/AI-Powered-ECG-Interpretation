"""Transactional account messages. Never log recipients, codes or SMTP error bodies."""
from concurrent.futures import ThreadPoolExecutor
from email.message import EmailMessage
import logging
import os
import re
import smtplib
import ssl
from threading import BoundedSemaphore


_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="account-mail")
_slots = BoundedSemaphore(10)
_log = logging.getLogger(__name__)
SUBJECTS = {"register": "Verify your email", "link": "Confirm your account email",
            "reset": "Reset your password", "changed": "Your password changed"}
NOTICES = {
    "received": "We received your researcher application. You can check its progress under Credentials.",
    "review_needed": "A researcher application is ready for review. Open Credential checks in the owner dashboard.",
    "pending": "Your researcher application is under review. You can check the latest step under Credentials.",
    "verified": "Your researcher access is approved. Sign in again to open the research dashboard.",
    "correction": "Your researcher application needs a correction. Open Credentials to review and resubmit it.",
    "rejected": "Your researcher application was declined. You may submit corrected credentials for a new review.",
    "suspended": "Your account access has been suspended. Contact the project owner if you believe this is an error.",
    "recheck": "Research access is paused for verification. Sign in to check your credential application."
}


def normalize(value):
    address = value.strip().lower()
    if not address.isascii() or len(address) > 254 or address.count("@") != 1:
        return None
    local, domain = address.split("@")
    if not re.fullmatch(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}", local):
        return None
    if local.startswith(".") or local.endswith(".") or ".." in local or "." not in domain:
        return None
    if any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
           for label in domain.split(".")):
        return None
    return address


def settings():
    host, port, user, password, sender = (os.getenv("ECG_SMTP_"+key, "") for key in
                                         ("HOST", "PORT", "USER", "PASSWORD", "FROM"))
    if not host or port not in ("465", "587") or not user or not password or not normalize(sender):
        return None
    return host, int(port), user, password, sender


def deliver(config, address, purpose, code):
    host, port, user, password, sender = config
    message = EmailMessage()
    message["From"], message["To"] = sender, address
    message["Subject"] = "ECG Research · " + ("Credential review update" if purpose in NOTICES else SUBJECTS[purpose])
    if purpose in NOTICES:
        message.set_content(NOTICES[purpose] + "\n\nUse the ECG Research website you registered with. "
                            "Do not reply with identity documents or patient information.")
    elif purpose == "changed":
        message.set_content("Your ECG Research password changed. All sessions were signed out. "
                            "If this was unexpected, reset your password and contact the project owner.")
    else:
        message.set_content(f"{SUBJECTS[purpose]} on the ECG Research page using this code.\n\n"
                            f"{code}\n\nIt expires in 15 minutes. Never share the code. "
                            "If you did not request it, ignore this email.")
    context = ssl.create_default_context()
    smtp = (smtplib.SMTP_SSL(host, port, timeout=8, context=context) if port == 465 else
            smtplib.SMTP(host, port, timeout=8))
    with smtp:
        if port == 587:
            smtp.starttls(context=context)
        smtp.login(user, password)
        smtp.send_message(message)


def enqueue(config, address, purpose, code=None):
    # Queue no-op deliveries too. Provider timing must not disclose account membership.
    if not config or not _slots.acquire(blocking=False):
        return False

    def work():
        try:
            if address:
                deliver(config, address, purpose, code)
        except Exception:
            _log.warning("Account mail delivery failed, purpose=%s", purpose)
        finally:
            _slots.release()
    try:
        _pool.submit(work)
    except RuntimeError:
        _slots.release()
        return False
    return True
