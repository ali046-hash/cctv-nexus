"""Account emergency tool for the server console: list and end login sessions, set a temporary
password. Works also when nobody can log in to the application (for example a lost or misused
admin password).

    python tools/sessions_admin.py list   --user admin
    python tools/sessions_admin.py revoke --user admin           every open session of the account ends at once
    python tools/sessions_admin.py reset-password --user admin   asks for a temporary password (twice, not shown);
                                                                 every session ends; it must be changed at the
                                                                 next login

Every action goes to the audit trail (hash chain) as "sunucu-konsolu", with this computer's name.
Uses MONGO_URL / DB_NAME from backend/.env; with MongoDB authentication on, give the admin
connection with --env-file. Nothing is printed that could reveal a password.
"""
import argparse
import getpass
import socket
import sys
from datetime import datetime, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

import bcrypt  # noqa: E402
from dotenv import load_dotenv  # noqa: E402
from pymongo import MongoClient  # noqa: E402

import audit_chain  # noqa: E402
import password_rules  # noqa: E402

ACTOR = "sunucu-konsolu"


def _db():
    import os
    uri = os.environ.get("MONGO_ADMIN_URL") or os.environ["MONGO_URL"]
    return MongoClient(uri, serverSelectionTimeoutMS=8000, appname="cctv-sessions-admin")[os.environ["DB_NAME"]]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _user(db, username: str) -> dict:
    u = db.users.find_one({"username": username.strip().lower()}, {"_id": 0, "id": 1, "username": 1, "role": 1})
    if not u:
        sys.exit(f"Kullanıcı bulunamadı: {username}")
    return u


def _audit(db, entity, entity_id, action, label, **extra):
    entry = audit_chain.new_entry(entity, entity_id, action, ACTOR, label)
    entry.update(host=socket.gethostname(), **extra)
    audit_chain.append_sync(db.audit_logs, entry)


def cmd_list(db, a):
    u = _user(db, a.user)
    rows = list(db.sessions.find({"user_id": u["id"], "revoked_at": None, "expires_at": {"$gt": _now()}},
                                 {"_id": 0, "sid": 1, "ip": 1, "browser": 1, "created_at": 1, "expires_at": 1}).sort("created_at", -1))
    print(f"{u['username']} ({u['role']}): {len(rows)} açık oturum")
    for r in rows:
        print(f"  oturum {r['sid'][:8]}  giriş {r['created_at'][:19]}Z  bitiş {r['expires_at'][:19]}Z  {r.get('ip')}  {r.get('browser')}")
    return 0


def _revoke(db, u, reason) -> int:
    return db.sessions.update_many({"user_id": u["id"], "revoked_at": None},
                                   {"$set": {"revoked_at": _now(), "revoked_reason": reason, "revoked_by": ACTOR}}).modified_count


def cmd_revoke(db, a):
    u = _user(db, a.user)
    n = _revoke(db, u, "sunucu konsolundan kapatıldı")
    _audit(db, "auth", u["id"], "sessions-revoked", f"{u['username']} · {n} oturum kapatıldı (sunucu konsolu)", ended_sessions=n)
    print(f"{u['username']}: {n} oturum kapatıldı. Hesap sahibi tekrar giriş yapmalı.")
    return 0


def cmd_reset(db, a):
    u = _user(db, a.user)
    pw = getpass.getpass("Geçici şifre: ")
    if pw != getpass.getpass("Geçici şifre (tekrar): "):
        sys.exit("Şifreler aynı değil; hiçbir şey değiştirilmedi.")
    problem = password_rules.problem(pw, u["username"])
    if problem:
        sys.exit(f"{problem}; hiçbir şey değiştirilmedi.")
    db.users.update_one({"id": u["id"]}, {"$set": {
        "password_hash": bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode(),
        "pw_changed_at": int(datetime.now(timezone.utc).timestamp()), "must_change_password": True}})
    db.login_attempts.delete_many({"identifier": {"$regex": f"^user:{u['username']}(:|$)"}})
    n = _revoke(db, u, "şifre sunucu konsolundan sıfırlandı")
    entry = audit_chain.new_entry("user", u["id"], "update", ACTOR, f"{u['username']} şifre",
                                  [{"field": "password", "old": "***", "new": "sunucu konsolundan sıfırlandı"}])
    entry.update(host=socket.gethostname(), ended_sessions=n)
    audit_chain.append_sync(db.audit_logs, entry)
    print(f"{u['username']}: geçici şifre ayarlandı, {n} oturum kapatıldı. İlk girişte yeni şifre istenecek.")
    return 0


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--env-file")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("list", "revoke", "reset-password"):
        sub.add_parser(name).add_argument("--user", required=True)
    a = ap.parse_args()
    load_dotenv(BACKEND / ".env")
    if a.env_file:
        load_dotenv(a.env_file, override=True)
    db = _db()
    return {"list": cmd_list, "revoke": cmd_revoke, "reset-password": cmd_reset}[a.cmd](db, a)


if __name__ == "__main__":
    sys.exit(main())
