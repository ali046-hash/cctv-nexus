"""Server-side login sessions.

Every access token names a session (sid) recorded in the `sessions` collection, with the client's
IP address, browser and login time. A token is accepted only while its session exists and has not
been ended, so a session can be ended at once - logout, password change, "end all sessions" by an
admin, a restore from a server backup - instead of staying usable until the token expires.
The session of the request being served is kept in a context variable so the audit trail can
record which session made each change.
"""
import re
import secrets
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone

CURRENT: ContextVar = ContextVar("cctv_session", default=None)  # {"sid", "ip", "ua"} of this request
UA_MAX = 300
KEEP_DAYS = 90  # ended or expired session records are removed this long after they expire (TTL index)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def client_info(request) -> tuple[str, str]:
    ip = request.client.host if request.client else "unknown"
    return ip, (request.headers.get("user-agent") or "")[:UA_MAX]


def browser_name(ua: str) -> str:
    """A short, readable name for a User-Agent string ("Edge 131 · Windows")."""
    ua = ua or ""
    if not ua:
        return "bilinmiyor"
    for pattern, name in ((r"Edg/(\d+)", "Edge"), (r"OPR/(\d+)", "Opera"), (r"Firefox/(\d+)", "Firefox"),
                          (r"Chrome/(\d+)", "Chrome"), (r"Version/(\d+).*Safari", "Safari"),
                          (r"python-requests/([\d.]+)", "Python betiği"), (r"curl/([\d.]+)", "curl")):
        m = re.search(pattern, ua)
        if m:
            browser = f"{name} {m.group(1).split('.')[0]}"
            break
    else:
        browser = ua[:40]
    for key, system in (("Windows", "Windows"), ("Android", "Android"), ("iPhone", "iPhone"), ("iPad", "iPad"),
                        ("Mac OS X", "macOS"), ("Linux", "Linux")):
        if key in ua:
            return f"{browser} · {system}"
    return browser


async def create(db, user: dict, ip: str, ua: str, hours: int) -> dict:
    now = utcnow()
    doc = {
        "sid": secrets.token_hex(16),
        "user_id": user["id"], "username": user.get("username", ""), "role": user.get("role", "user"),
        "ip": ip, "user_agent": ua, "browser": browser_name(ua),
        "created_at": now.isoformat(), "expires_at": (now + timedelta(hours=hours)).isoformat(),
        "purge_at": now + timedelta(hours=hours, days=KEEP_DAYS),
        "revoked_at": None, "revoked_reason": None, "revoked_by": None,
    }
    await db.sessions.insert_one(doc.copy())
    return doc


async def is_active(db, sid: str | None, user_id: str) -> bool:
    if not sid:
        return False  # tokens from before server-side sessions: a new login is needed
    s = await db.sessions.find_one({"sid": sid}, {"_id": 0, "user_id": 1, "revoked_at": 1, "expires_at": 1})
    return bool(s) and s.get("user_id") == user_id and not s.get("revoked_at") and s.get("expires_at", "") > utcnow().isoformat()


async def revoke(db, reason: str, by: str, user_id: str | None = None, sid: str | None = None,
                 keep_sid: str | None = None) -> int:
    """Ends sessions (one, or all of a user, optionally keeping the caller's own). Returns how many."""
    q: dict = {"revoked_at": None}
    if user_id:
        q["user_id"] = user_id
    if sid:
        q["sid"] = sid
    elif keep_sid:
        q["sid"] = {"$ne": keep_sid}
    r = await db.sessions.update_many(q, {"$set": {"revoked_at": utcnow().isoformat(), "revoked_reason": reason, "revoked_by": by}})
    return r.modified_count


async def active(db, user_id: str) -> list[dict]:
    rows = await db.sessions.find({"user_id": user_id, "revoked_at": None, "expires_at": {"$gt": utcnow().isoformat()}},
                                  {"_id": 0, "purge_at": 0}).sort("created_at", -1).to_list(200)
    return rows


async def ensure_indexes(db):
    await db.sessions.create_index("sid", unique=True)
    await db.sessions.create_index([("user_id", 1), ("revoked_at", 1)])
    await db.sessions.create_index("purge_at", expireAfterSeconds=0)
