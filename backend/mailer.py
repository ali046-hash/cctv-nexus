"""Sending e-mail with attachments (PDF reports).

Two ways, chosen by the settings in .env:
  - SMTP_HOST: the casino's own mail server on the LAN (works without internet). SMTP_PORT
    (default 587), SMTP_USER / SMTP_PASSWORD (optional), SMTP_SECURITY = starttls | ssl | none
    (default starttls), SENDER_EMAIL.
  - RESEND_API_KEY: the Resend service (needs internet).
SMTP wins when both are set. Without either, sending is off and the app says so.
"""
import os
import re
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr
from typing import Annotated

import resend
from pydantic import AfterValidator

_ADDRESS = re.compile(r"^[A-Za-z0-9._%+'-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$")


def check_address(value: str) -> str:
    """An e-mail address. Internal names of a LAN mail server (mudur@casino.local) are allowed,
    which pydantic's EmailStr refuses as "special-use" domains."""
    value = (value or "").strip()
    if len(value) > 254 or not _ADDRESS.match(value):
        raise ValueError(f"Geçersiz e-posta adresi: {value[:60]}")
    return value


Address = Annotated[str, AfterValidator(check_address)]


def config() -> dict:
    smtp = (os.environ.get("SMTP_HOST") or "").strip()
    sender = os.environ.get("SENDER_EMAIL") or ("onboarding@resend.dev" if not smtp else "")
    if smtp:
        return {"enabled": bool(sender), "transport": "smtp", "sender": sender,
                "problem": "" if sender else "SENDER_EMAIL ayarlı değil."}
    if os.environ.get("RESEND_API_KEY"):
        return {"enabled": True, "transport": "resend", "sender": sender, "problem": ""}
    return {"enabled": False, "transport": None, "sender": sender,
            "problem": "E-posta ayarlı değil: yöneticiniz yerel posta sunucusunu (SMTP_HOST) ya da RESEND_API_KEY ayarını tanımlamalı."}


def text_to_html(text: str) -> str:
    safe = (text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return ('<div style="font-family: Arial, Helvetica, sans-serif; font-size: 14px; white-space: pre-wrap; '
            f'line-height: 1.5; color:#0f172a;">{safe}</div>')


def send(to: list[str], subject: str, text: str, attachments: list[tuple[str, bytes, str]] = (), cc: list[str] = ()) -> str:
    """Sends the message; returns the provider's message id (or ""). Raises on failure."""
    cfg = config()
    if not cfg["enabled"]:
        raise RuntimeError(cfg["problem"] or "E-posta ayarlı değil.")
    if cfg["transport"] == "smtp":
        msg = EmailMessage()
        msg["From"] = formataddr(("CCTV NEXUS", cfg["sender"]))
        msg["To"] = ", ".join(to)
        if cc:
            msg["Cc"] = ", ".join(cc)
        msg["Subject"] = subject
        msg.set_content(text or "")
        msg.add_alternative(text_to_html(text), subtype="html")
        for name, data, mime in attachments:
            main, _, sub = (mime or "application/octet-stream").partition("/")
            msg.add_attachment(data, maintype=main, subtype=sub or "octet-stream", filename=name)
        host = os.environ["SMTP_HOST"].strip()
        port = int(os.environ.get("SMTP_PORT") or 587)
        security = (os.environ.get("SMTP_SECURITY") or "starttls").strip().lower()
        user, password = os.environ.get("SMTP_USER") or "", os.environ.get("SMTP_PASSWORD") or ""
        if security == "ssl":
            server = smtplib.SMTP_SSL(host, port, timeout=30, context=ssl.create_default_context())
        else:
            server = smtplib.SMTP(host, port, timeout=30)
        try:
            if security == "starttls":
                server.starttls(context=ssl.create_default_context())
            if user:
                server.login(user, password)
            server.send_message(msg)
        finally:
            try:
                server.quit()
            except Exception:
                pass
        return msg.get("Message-ID", "") or ""
    resend.api_key = os.environ.get("RESEND_API_KEY", "")
    params = {"from": cfg["sender"], "to": list(to), "subject": subject, "html": text_to_html(text)}
    if cc:
        params["cc"] = list(cc)
    if attachments:
        params["attachments"] = [{"filename": n, "content": list(d)} for n, d, _m in attachments]
    result = resend.Emails.send(params)
    return result.get("id", "") if isinstance(result, dict) else ""
