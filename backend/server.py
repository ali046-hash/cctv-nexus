from dotenv import load_dotenv
from pathlib import Path

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / ".env")

import hashlib
import json
import os
import re
import uuid
import logging
from contextlib import asynccontextmanager
import asyncio
import base64
import calendar
import shutil
import bcrypt
import jwt
import resend
from datetime import datetime, timezone, timedelta
from typing import List, Optional, Any

from fastapi import FastAPI, APIRouter, HTTPException, Request, Response, Depends, UploadFile, File, Header, Query
from fastapi.responses import FileResponse, StreamingResponse
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
from pymongo.errors import DuplicateKeyError
from pydantic import BaseModel, Field, EmailStr
from io import BytesIO

from lookups import (
    SUBJECTS, CORRECT_OPTIONS, SURVEILLANCE_TEAM, MANAGERS,
    PIT_BOSSES, DEALERS, GAMES, TIP_BOXES, INCIDENT_LOCATIONS, ROLES_INCIDENT,
    PLAQUE_DENOMS, CASH_USD_DENOMS, CASH_EUR_DENOMS, CASH_TRY_DENOMS, CASH_GBP_DENOMS,
    BLACKLIST_SUBJECTS, BLACKLIST_KARAR, BLACKLIST_LOCATIONS,
)
from floats_data import FLOATS, FLOAT_DENOMS
from pdf_export import (
    export_incident_pdf, export_cash_pdf, export_tip_pdf,
    export_incidents_monthly_pdf, export_cash_monthly_pdf, export_tip_monthly_pdf,
    export_blacklist_pdf, export_incident_stats_pdf, export_log_pdf, export_visitors_pdf,
    export_dealer_eval_pdf, export_manager_shifts_pdf,
)
from stats import compute_incident_stats
import realtime
import audit_chain
import password_rules
import sessions
import backup
import licensing
import photos
import mailer
import notes
import list_reports
from version import VERSION

# ---------------- Setup ----------------
mongo_url = os.environ["MONGO_URL"]
if mongo_url.startswith("mongomock://"):
    # In-memory database for automated tests / demos (requirements-dev.txt). Data is not persisted.
    from mongomock_motor import AsyncMongoMockClient
    client = AsyncMongoMockClient()
else:
    client = AsyncIOMotorClient(mongo_url)
db = client[os.environ["DB_NAME"]]

JWT_SECRET = os.environ["JWT_SECRET"]
JWT_ALG = "HS256"

RESEND_API_KEY = os.environ.get("RESEND_API_KEY", "")
SENDER_EMAIL = os.environ.get("SENDER_EMAIL", "onboarding@resend.dev")
if RESEND_API_KEY:
    resend.api_key = RESEND_API_KEY

# ---------------- File storage (local disk) ----------------
# Uploaded photos and database backups are written under STORAGE_DIR
# (default: backend/storage). Keep this folder in your server backup routine.
APP_NAME = os.environ.get("APP_NAME", "cctv-nexus")
STORAGE_DIR = Path(os.environ.get("STORAGE_DIR") or (ROOT_DIR / "storage")).resolve()

MIME_TYPES = {
    "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png",
    "gif": "image/gif", "webp": "image/webp", "bmp": "image/bmp",
    "heic": "image/heic", "heif": "image/heif",
}


def _storage_file(path: str) -> Path:
    target = (STORAGE_DIR / path).resolve()
    if STORAGE_DIR not in target.parents:
        raise ValueError("invalid storage path")
    return target


def put_object(path: str, data: bytes, content_type: str) -> dict:
    target = _storage_file(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".part")
    tmp.write_bytes(data)
    tmp.replace(target)
    return {"path": path, "size": len(data)}


def get_object(path: str) -> tuple[bytes, str]:
    target = _storage_file(path)
    if not target.is_file():
        raise FileNotFoundError(path)
    ext = target.suffix.lstrip(".").lower()
    return target.read_bytes(), MIME_TYPES.get(ext, "application/octet-stream")


@asynccontextmanager
async def lifespan(_app):
    await on_startup()
    yield
    await on_shutdown()


app = FastAPI(title="CCTV Nexus API", version=VERSION, lifespan=lifespan)
api = APIRouter(prefix="/api")

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


# ---------------- Helpers ----------------
def hash_password(pw: str) -> str:
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode()


def verify_password(pw: str, hashed: str) -> bool:
    return bcrypt.checkpw(pw.encode(), hashed.encode())


SESSION_HOURS = max(1, int(os.environ.get("SESSION_HOURS", "12") or 12))


def create_access_token(user_id: str, username: str, sid: str) -> str:
    payload = {
        "sub": user_id, "username": username, "sid": sid,
        "exp": datetime.now(timezone.utc) + timedelta(hours=SESSION_HOURS),
        "iat": int(datetime.now(timezone.utc).timestamp()),
        "type": "access",
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALG)


async def open_session(user: dict, request: Request) -> tuple[str, dict]:
    """A new server-side session for this client and its token."""
    ip, ua = sessions.client_info(request)
    s = await sessions.create(db, user, ip, ua, SESSION_HOURS)
    return create_access_token(user["id"], user["username"], s["sid"]), s


# Endpoints a user may still call while a password change is pending
PW_CHANGE_ALLOWED = ("/api/auth/me", "/api/auth/change-password", "/api/auth/logout")


async def get_current_user(request: Request) -> dict:
    # Only the Authorization header is accepted. Browsers never attach it on their own,
    # which keeps the API immune to cross-site request forgery.
    auth = request.headers.get("Authorization", "")
    token = auth[7:] if auth.startswith("Bearer ") else None
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALG])
        if payload.get("type") != "access":
            raise HTTPException(status_code=401, detail="Invalid token type")
        user = await db.users.find_one({"id": payload["sub"]})
        if not user:
            raise HTTPException(status_code=401, detail="User not found")
        if user.get("pw_changed_at", 0) > payload.get("iat", 0):
            raise HTTPException(status_code=401, detail="Şifre değişti, tekrar giriş yapın")
        # The session must still be open: logout, a password change or "end sessions" closes it
        if not await sessions.is_active(db, payload.get("sid"), user["id"]):
            raise HTTPException(status_code=401, detail="Oturum sona erdi, tekrar giriş yapın")
        ip, ua = sessions.client_info(request)
        sessions.CURRENT.set({"sid": payload["sid"], "ip": ip, "ua": ua})
        user.pop("_id", None)
        user.pop("password_hash", None)
        user.pop("pw_changed_at", None)
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token")
    user["must_change_password"] = bool(user.get("must_change_password"))
    if user["must_change_password"] and request.url.path not in PW_CHANGE_ALLOWED:
        raise HTTPException(status_code=403, detail="Devam etmeden önce şifrenizi değiştirmeniz gerekiyor")
    mod = next((m for p, m in MODULE_PREFIXES if request.url.path.startswith(p)), None)
    if mod and not user_allowed(user, mod):
        raise HTTPException(status_code=403, detail="Bu modüle erişim yetkiniz yok")
    user["modules"] = user_modules(user)
    return user


ALL_MODULES = ["incidents", "cashcount", "tipcount", "cctvlog", "blacklist", "dealer", "manager"]
MODULE_PREFIXES = [
    ("/api/incidents", "incidents"), ("/api/cashcounts", "cashcount"), ("/api/tipcounts", "tipcount"),
    ("/api/logs", "cctvlog"), ("/api/blacklist", "blacklist"),
    ("/api/visitors", "cashcount"), ("/api/dealer-evals", "dealer"),
    ("/api/manager-shifts", "manager"), ("/api/stats/incidents", "incidents"),
    ("/api/notes", "cctvlog"),
]


def user_modules(user: dict) -> List[str]:
    if user.get("role") == "admin" or user.get("modules") is None:
        return list(ALL_MODULES)
    return [m for m in user["modules"] if m in ALL_MODULES]


def user_allowed(user: dict, mod: str) -> bool:
    return mod in user_modules(user)


def require_admin(current: dict):
    if current.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Sadece admin silebilir")


def _audit_val(v):
    if isinstance(v, (list, dict)):
        return None
    s = "" if v is None else str(v)
    return s[:200]


def _audit_norm(v):
    if isinstance(v, list):
        return [x for x in v if not (isinstance(x, dict) and not any(x.values())) and x not in ("", None)]
    return v


# The audit trail is a hash chain: every entry stores its sequence number, the hash of the entry
# before it (`prev`) and its own hash. Changing, removing or inserting an entry breaks the chain,
# which GET /audit-logs/verify reports. Entries written before the chain existed have no `seq`
# and are reported as "legacy".
AUDIT_GENESIS = audit_chain.GENESIS
_audit_lock = asyncio.Lock()
_audit_hash = audit_chain.entry_hash  # shared with the backup tool, which records restores


async def audit(entity: str, entity_id: str, action: str, current: dict, label: str = "", before: dict = None,
                after: dict = None, extra: dict = None):
    changes = []
    if action == "update" and before is not None and after is not None:
        for k, new in after.items():
            old = before.get(k)
            if k in ("updated_at", "month") or _audit_norm(old) == _audit_norm(new):
                continue
            changes.append({"field": k, "old": _audit_val(old), "new": _audit_val(new)})
        if not changes:
            return
    entry = {
        "id": str(uuid.uuid4()),
        "entity": entity,
        "entity_id": entity_id,
        "label": label,
        "action": action,
        "username": current.get("username", ""),
        "at": datetime.now(timezone.utc).isoformat(),
        "changes": changes,
    }
    ctx = sessions.CURRENT.get()
    if ctx:  # which login session made the change, and from where
        entry["sid"], entry["ip"] = ctx["sid"], ctx["ip"]
    if extra:
        entry.update(extra)
    async with _audit_lock:
        for attempt in range(5):
            last = await db.audit_logs.find_one({"seq": {"$exists": True}}, {"_id": 0, "seq": 1, "hash": 1}, sort=[("seq", -1)])
            entry["seq"] = (last["seq"] + 1) if last else 1
            entry["prev"] = last["hash"] if last else AUDIT_GENESIS
            entry["hash"] = _audit_hash(entry["prev"], entry)
            try:
                await db.audit_logs.insert_one(dict(entry))
                return
            except DuplicateKeyError:
                # Another writer (the server console tool) took this sequence number: link again
                if attempt == 4:
                    raise


async def verify_audit_chain() -> dict:
    legacy = await db.audit_logs.count_documents({"seq": {"$exists": False}})
    rows = await db.audit_logs.find({"seq": {"$exists": True}}, {"_id": 0}).sort("seq", 1).to_list(None)
    return audit_chain.verify_rows(rows, legacy)



def clean(doc: dict) -> dict:
    doc.pop("_id", None)
    return doc


# ---------------- Models ----------------
class LoginRequest(BaseModel):
    username: str
    password: str


class RegisterRequest(BaseModel):
    username: str
    password: str
    name: str = ""
    role: str = "user"


class IncidentParty(BaseModel):
    role: str = ""
    name: str = ""


class IncidentReport(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    report_no: int = 0
    location: str = ""
    date: str = ""  # YYYY-MM-DD
    time: str = ""  # HH:MM
    subject: str = ""
    value: float = 0
    correct: str = ""
    parties: List[IncidentParty] = []
    explanation: str = ""
    team_member: str = ""
    images: List[str] = Field(default_factory=list)  # base64 data URLs
    created_by: str = ""
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class IncidentCreate(BaseModel):
    location: str = ""
    date: str = ""
    time: str = ""
    subject: str = ""
    value: float = 0
    correct: str = ""
    parties: List[IncidentParty] = []
    explanation: str = ""
    team_member: str = ""
    images: List[str] = Field(default_factory=list)


class CashTableRow(BaseModel):
    game_code: str = ""  # AR, BJ, ...
    table_no: int = 0
    float_qty: dict = Field(default_factory=dict)  # Float starting chip qty (from Floats sheet)
    plaque: dict = Field(default_factory=dict)  # AR/BJ Cash Count Sheet — manual Plaque chip count
    close: dict = Field(default_factory=dict)  # Tables Close grid — closing chip counts
    close_time: str = ""                        # Tables Close time
    cash_usd: dict = Field(default_factory=dict)
    cash_eur: dict = Field(default_factory=dict)
    cash_try: dict = Field(default_factory=dict)
    cash_gbp: dict = Field(default_factory=dict)
    cash_usd_total: float = 0  # Machine-counted total — overrides per-denom sum when > 0
    cash_eur_total: float = 0
    cash_try_total: float = 0
    cash_gbp_total: float = 0
    slips: List[dict] = Field(default_factory=list)  # [{amount, slip_number, time}]
    fill: float = 0   # legacy / fallback
    credit: float = 0  # legacy / fallback

    model_config = {"extra": "allow"}


class CashGameRow(BaseModel):
    name: str
    code: str = ""
    gameCode: str = ""
    fill: float = 0
    credit: float = 0
    drop: float = 0
    chips: dict = Field(default_factory=dict)

    model_config = {"extra": "allow"}


class CashCountSession(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    date: str = ""
    rates: dict = Field(default_factory=lambda: {"try": 0, "eur": 0, "gbp": 0})
    games: List[CashGameRow] = []   # kept for backward compatibility
    tables: List[CashTableRow] = []  # the real per-table entry (new schema)
    slot_drop: float = 0
    slot_result: float = 0
    cash_game_result: float = 0
    notes: str = ""
    created_by: str = ""
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class CashCountCreate(BaseModel):
    date: str = ""
    rates: dict = Field(default_factory=lambda: {"try": 0, "eur": 0, "gbp": 0})
    games: List[CashGameRow] = []
    tables: List[CashTableRow] = []
    slot_drop: float = 0
    slot_result: float = 0
    cash_game_result: float = 0
    notes: str = ""


class TipItem(BaseModel):
    name: str
    usd: float = 0
    eur: float = 0
    try_: float = Field(0, alias="try")
    gbp: float = 0

    model_config = {"populate_by_name": True}


class TipCountSession(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    date: str = ""
    rates: dict = Field(default_factory=lambda: {"eur": 0, "try": 0, "gbp": 0})
    items: List[dict] = []
    notes: str = ""
    created_by: str = ""
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class TipCountCreate(BaseModel):
    date: str = ""
    rates: dict = Field(default_factory=lambda: {"eur": 0, "try": 0, "gbp": 0})
    items: List[dict] = []
    notes: str = ""


# ---------------- Auth Routes ----------------
@api.post("/auth/login")
async def login(body: LoginRequest, request: Request):
    username = body.username.strip().lower()
    # Lock per username + client IP so a third party cannot lock out a user from another PC
    client_ip, ua = sessions.client_info(request)
    ident = f"user:{username}:{client_ip}"
    now = datetime.now(timezone.utc)
    att = await db.login_attempts.find_one({"identifier": ident})
    if att and att.get("locked_until") and att["locked_until"] > now.isoformat():
        raise HTTPException(status_code=429, detail="Çok fazla hatalı deneme. 15 dakika sonra tekrar deneyin.")
    user = await db.users.find_one({"username": username})
    # Admin logins (successful or not) go to the audit trail with IP, browser and session
    is_admin = bool(user) and user.get("role") == "admin"
    seen = {"ip": client_ip, "ua": ua, "browser": sessions.browser_name(ua)}
    if not user or not verify_password(body.password, user["password_hash"]):
        fails = (att or {}).get("count", 0) + 1
        upd = {"count": fails}
        if fails >= 5:
            upd = {"count": 0, "locked_until": (now + timedelta(minutes=15)).isoformat()}
        await db.login_attempts.update_one({"identifier": ident}, {"$set": upd}, upsert=True)
        if is_admin:  # IP and browser are fields of the entry (shown under the label)
            locked = fails >= 5
            await audit("auth", user["id"], "login-locked" if locked else "login-failed", {"username": username},
                        f"{username} · " + ("5 hatalı deneme, 15 dk kilitlendi" if locked else "hatalı şifre"), extra=seen)
        raise HTTPException(status_code=401, detail="Invalid username or password")
    await db.login_attempts.delete_one({"identifier": ident})
    token, s = await open_session(user, request)
    if is_admin:
        await audit("auth", user["id"], "login", {"username": user["username"]}, f"{user['username']} giriş",
                    extra={**seen, "sid": s["sid"], "login_at": s["created_at"]})
    return {
        "id": user["id"], "username": user["username"],
        "name": user.get("name", ""), "role": user.get("role", "user"),
        "modules": user_modules(user),
        "must_change_password": bool(user.get("must_change_password")),
        "theme": theme_of(user),
        "token": token,
    }


@api.post("/auth/register")
async def register(body: RegisterRequest, current=Depends(get_current_user)):
    if current.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Only admin can add users")
    username = body.username.strip().lower()
    if not username or " " in username:
        raise HTTPException(status_code=400, detail="Username must not contain spaces")
    if body.role not in ("user", "admin"):
        raise HTTPException(status_code=400, detail="Geçersiz rol")
    existing = await db.users.find_one({"username": username})
    if existing:
        raise HTTPException(status_code=400, detail="Username already exists")
    _check_new_password(body.password, username)
    await license_manager.check_user_limit()
    doc = {
        "id": str(uuid.uuid4()),
        "username": username,
        "name": body.name or username,
        "role": body.role,
        "password_hash": hash_password(body.password),
        # The admin chose this password, so the user replaces it on first login
        "must_change_password": True,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.users.insert_one(doc)
    return {"id": doc["id"], "username": doc["username"], "name": doc["name"], "role": doc["role"]}


@api.post("/auth/logout")
async def logout(request: Request, response: Response):
    response.delete_cookie("access_token", path="/")  # the session cookie of older versions
    try:
        current = await get_current_user(request)
    except HTTPException:
        return {"ok": True}  # already ended or never valid
    ctx = sessions.CURRENT.get() or {}
    await sessions.revoke(db, "çıkış", current.get("username", ""), sid=ctx.get("sid"))
    if current.get("role") == "admin":
        await audit("auth", current["id"], "logout", current, f"{current['username']} çıkış")
    return {"ok": True}


@api.get("/auth/me")
async def me(current=Depends(get_current_user)):
    current["theme"] = theme_of(current)
    return current


# Interface theme, kept per user account (the same look on every PC the user signs in on):
# "light-pro" (Açık, the default) or "night" (Gece Modu)
THEMES = ("light-pro", "night")
DEFAULT_THEME = "light-pro"


def theme_of(user: dict) -> str:
    """The user's theme; one that no longer exists (the earlier dark themes) gives the default."""
    theme = user.get("theme")
    return theme if theme in THEMES else DEFAULT_THEME


class PreferencesBody(BaseModel):
    theme: str


@api.put("/auth/preferences")
async def set_preferences(body: PreferencesBody, current=Depends(get_current_user)):
    if body.theme not in THEMES:
        raise HTTPException(status_code=400, detail="Bilinmeyen tema")
    await db.users.update_one({"id": current["id"]}, {"$set": {"theme": body.theme}})
    return {"theme": body.theme}


@api.get("/auth/users")
async def list_users(current=Depends(get_current_user)):
    if current.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Yetkisiz")
    users = await db.users.find({}, {"_id": 0, "password_hash": 0}).to_list(500)
    for u in users:
        u["modules"] = user_modules(u)
    return users


@api.delete("/auth/users/{user_id}")
async def delete_user(user_id: str, current=Depends(get_current_user)):
    if current.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Yetkisiz")
    if user_id == current.get("id"):
        raise HTTPException(status_code=400, detail="Kendinizi silemezsiniz")
    await db.users.delete_one({"id": user_id})
    await sessions.revoke(db, "kullanıcı silindi", current.get("username", ""), user_id=user_id)
    return {"ok": True}


@api.get("/auth/users/{user_id}/sessions")
async def list_user_sessions(user_id: str, current=Depends(get_current_user)):
    """Open sessions of a user: IP, browser, login time. Admin only."""
    require_admin(current)
    mine = (sessions.CURRENT.get() or {}).get("sid")
    return [{"sid": r["sid"][:8], "ip": r.get("ip"), "browser": r.get("browser"), "created_at": r.get("created_at"),
             "expires_at": r.get("expires_at"), "current": r["sid"] == mine} for r in await sessions.active(db, user_id)]


@api.post("/auth/users/{user_id}/revoke-sessions")
async def revoke_user_sessions(user_id: str, current=Depends(get_current_user)):
    """Ends every open session of a user at once (their next request asks them to log in again).
    For the admin's own account, the session making this request stays open. Admin only."""
    require_admin(current)
    target = await db.users.find_one({"id": user_id}, {"_id": 0, "username": 1})
    if not target:
        raise HTTPException(status_code=404, detail="Kullanıcı bulunamadı")
    keep = (sessions.CURRENT.get() or {}).get("sid") if user_id == current.get("id") else None
    n = await sessions.revoke(db, "admin oturumları kapattı", current.get("username", ""), user_id=user_id, keep_sid=keep)
    await audit("auth", user_id, "sessions-revoked", current,
                f"{target['username']} · {n} oturum kapatıldı" + (" (bu oturum hariç)" if keep else ""), extra={"ended_sessions": n})
    return {"ok": True, "revoked": n, "kept_current": bool(keep)}


class ModulesUpdate(BaseModel):
    modules: List[str]


class PasswordChange(BaseModel):
    current_password: str
    new_password: str


class PasswordReset(BaseModel):
    new_password: str


PASSWORD_MIN_LEN = password_rules.PASSWORD_MIN_LEN
WEAK_PASSWORDS = password_rules.WEAK_PASSWORDS


def _check_new_password(pw: str, username: str = ""):
    problem = password_rules.problem(pw, username)
    if problem:
        raise HTTPException(status_code=400, detail=problem)


@api.post("/auth/change-password")
async def change_password(body: PasswordChange, request: Request, current=Depends(get_current_user)):
    ident = f"pwchange:{current['id']}"
    att = await db.login_attempts.find_one({"identifier": ident}) or {}
    now = datetime.now(timezone.utc)
    if att.get("locked_until", "") > now.isoformat():
        raise HTTPException(status_code=429, detail="Çok fazla hatalı deneme. 15 dakika sonra tekrar deneyin.")
    user = await db.users.find_one({"id": current["id"]})
    if not user or not verify_password(body.current_password, user["password_hash"]):
        fails = att.get("count", 0) + 1
        upd = {"count": 0, "locked_until": (now + timedelta(minutes=15)).isoformat()} if fails >= 5 else {"count": fails}
        await db.login_attempts.update_one({"identifier": ident}, {"$set": upd}, upsert=True)
        raise HTTPException(status_code=400, detail="Mevcut şifre yanlış")
    _check_new_password(body.new_password, current.get("username", ""))
    if body.new_password == body.current_password:
        raise HTTPException(status_code=400, detail="Yeni şifre mevcut şifreyle aynı olamaz")
    await db.login_attempts.delete_one({"identifier": ident})
    changed = int(now.timestamp())
    await db.users.update_one(
        {"id": current["id"]},
        {"$set": {"password_hash": hash_password(body.new_password), "pw_changed_at": changed},
         "$unset": {"must_change_password": ""}},
    )
    # Every session of this account ends (other PCs included); this client gets a new one
    ended = await sessions.revoke(db, "şifre değişti", current.get("username", ""), user_id=current["id"])
    await audit("user", current["id"], "update", current, f"{current.get('username')} şifre", {"password": "***"},
                {"password": "değiştirildi"}, extra={"ended_sessions": ended})
    token, _ = await open_session(user, request)
    return {"ok": True, "token": token}


@api.put("/auth/users/{user_id}/password")
async def reset_user_password(user_id: str, body: PasswordReset, current=Depends(get_current_user)):
    if current.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Yetkisiz")
    target = await db.users.find_one({"id": user_id}, {"_id": 0, "username": 1})
    if not target:
        raise HTTPException(status_code=404, detail="Kullanıcı bulunamadı")
    _check_new_password(body.new_password, target["username"])
    upd = {"password_hash": hash_password(body.new_password), "pw_changed_at": int(datetime.now(timezone.utc).timestamp())}
    if user_id != current.get("id"):
        upd["must_change_password"] = True  # temporary password set by the admin
    await db.users.update_one({"id": user_id}, {"$set": upd})
    uname = re.escape(target["username"])
    await db.login_attempts.delete_many({"identifier": {"$regex": f"^user:{uname}(:|$)"}})
    keep = (sessions.CURRENT.get() or {}).get("sid") if user_id == current.get("id") else None
    ended = await sessions.revoke(db, "şifre admin tarafından sıfırlandı", current.get("username", ""), user_id=user_id, keep_sid=keep)
    await audit("user", user_id, "update", current, f"{target['username']} şifre", {"password": "***"},
                {"password": "admin sıfırladı"}, extra={"ended_sessions": ended})
    return {"ok": True}


@api.put("/auth/users/{user_id}/modules")
async def update_user_modules(user_id: str, body: ModulesUpdate, current=Depends(get_current_user)):
    if current.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Yetkisiz")
    mods = [m for m in body.modules if m in ALL_MODULES]
    res = await db.users.update_one({"id": user_id}, {"$set": {"modules": mods}})
    if not res.matched_count:
        raise HTTPException(status_code=404, detail="Kullanıcı bulunamadı")
    return {"id": user_id, "modules": mods}


# ---------------- Lookup Routes ----------------
async def get_team_members() -> List[str]:
    """Return live team-member list from DB (admin-managed)."""
    rows = await db.team_members.find({}, {"_id": 0, "name": 1}).sort("name", 1).to_list(500)
    if rows:
        return [r["name"] for r in rows]
    return list(SURVEILLANCE_TEAM)


@api.get("/lookups")
async def get_lookups(current=Depends(get_current_user)):
    # Overlay DB-managed lists over static defaults (admin can add/remove per-list)
    custom = await get_custom_lookups()
    return {
        "subjects": custom.get("subjects", SUBJECTS),
        "correct_options": CORRECT_OPTIONS,
        "team_members": await get_team_members(),
        "managers": custom.get("managers", MANAGERS),
        "pit_bosses": custom.get("pit_bosses", PIT_BOSSES),
        "dealers": custom.get("dealers", DEALERS),
        "games": GAMES,
        "tip_boxes": TIP_BOXES,
        "locations": custom.get("locations", INCIDENT_LOCATIONS),
        "incident_roles": custom.get("incident_roles", ROLES_INCIDENT),
        "plaque_denoms": PLAQUE_DENOMS,
        "cash_usd_denoms": CASH_USD_DENOMS,
        "cash_eur_denoms": CASH_EUR_DENOMS,
        "cash_try_denoms": CASH_TRY_DENOMS,
        "cash_gbp_denoms": CASH_GBP_DENOMS,
        "floats": FLOATS,
        "float_denoms": FLOAT_DENOMS,
        "blacklist_subjects": custom.get("blacklist_subjects", BLACKLIST_SUBJECTS),
        "blacklist_karar": custom.get("blacklist_karar", BLACKLIST_KARAR),
        "blacklist_locations": custom.get("blacklist_locations", BLACKLIST_LOCATIONS),
        "blacklist_talep_eden": custom.get("blacklist_talep_eden", SURVEILLANCE_TEAM),
    }


# ---------------- Custom lookups (admin-managed add/remove lists) ----------------
LOOKUP_DEFAULTS = {
    "subjects": SUBJECTS,
    "managers": MANAGERS,
    "pit_bosses": PIT_BOSSES,
    "dealers": DEALERS,
    "locations": INCIDENT_LOCATIONS,
    "blacklist_subjects": BLACKLIST_SUBJECTS,
    "blacklist_karar": BLACKLIST_KARAR,
    "blacklist_locations": BLACKLIST_LOCATIONS,
    "blacklist_talep_eden": SURVEILLANCE_TEAM,
    "incident_roles": ROLES_INCIDENT,
}


async def _ensure_lookup_seed(name: str):
    if name not in LOOKUP_DEFAULTS:
        raise HTTPException(status_code=400, detail="Bilinmeyen liste")
    doc = await db.custom_lookups.find_one({"name": name})
    if doc is None:
        await db.custom_lookups.insert_one({"name": name, "items": list(LOOKUP_DEFAULTS[name])})


async def get_custom_lookups() -> dict:
    out = {}
    docs = await db.custom_lookups.find({}, {"_id": 0, "name": 1, "items": 1}).to_list(50)
    for d in docs:
        out[d["name"]] = d.get("items") or []
    return out


class LookupItem(BaseModel):
    value: str


@api.get("/lookups/{name}")
async def read_lookup(name: str, current=Depends(get_current_user)):
    if name not in LOOKUP_DEFAULTS:
        raise HTTPException(status_code=400, detail="Bilinmeyen liste")
    await _ensure_lookup_seed(name)
    doc = await db.custom_lookups.find_one({"name": name}, {"_id": 0, "items": 1})
    return {"name": name, "items": (doc or {}).get("items", [])}


@api.post("/lookups/{name}")
async def add_lookup(name: str, body: LookupItem, current=Depends(get_current_user)):
    if current.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Yetkisiz")
    val = (body.value or "").strip()
    if not val:
        raise HTTPException(status_code=400, detail="Değer boş olamaz")
    await _ensure_lookup_seed(name)
    doc = await db.custom_lookups.find_one({"name": name})
    items = doc.get("items") or []
    if val in items:
        raise HTTPException(status_code=400, detail="Bu değer zaten var")
    items.append(val)
    await db.custom_lookups.update_one({"name": name}, {"$set": {"items": items}})
    return {"name": name, "items": items}


@api.delete("/lookups/{name}/{value}")
async def remove_lookup(name: str, value: str, current=Depends(get_current_user)):
    if current.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Yetkisiz")
    await _ensure_lookup_seed(name)
    doc = await db.custom_lookups.find_one({"name": name})
    items = [x for x in (doc.get("items") or []) if x != value]
    await db.custom_lookups.update_one({"name": name}, {"$set": {"items": items}})
    return {"name": name, "items": items}


# ---------------- Team Member Admin Routes ----------------
class TeamMemberCreate(BaseModel):
    name: str


@api.get("/team-members")
async def list_team_members(current=Depends(get_current_user)):
    return await get_team_members()


@api.post("/team-members")
async def create_team_member(body: TeamMemberCreate, current=Depends(get_current_user)):
    if current.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Yetkisiz")
    name = (body.name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="İsim boş olamaz")
    # Seed default list on first insert so removals stick
    existing_any = await db.team_members.find_one({})
    if existing_any is None:
        await db.team_members.insert_many([{"name": n} for n in SURVEILLANCE_TEAM])
    dup = await db.team_members.find_one({"name": name})
    if dup:
        raise HTTPException(status_code=400, detail="Bu isim zaten kayıtlı")
    await db.team_members.insert_one({"name": name})
    return {"ok": True, "team_members": await get_team_members()}


@api.delete("/team-members/{name}")
async def delete_team_member(name: str, current=Depends(get_current_user)):
    if current.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Yetkisiz")
    # Materialise default list before deletion so unmodified DB still removes correctly
    existing_any = await db.team_members.find_one({})
    if existing_any is None:
        await db.team_members.insert_many([{"name": n} for n in SURVEILLANCE_TEAM])
    res = await db.team_members.delete_one({"name": name})
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Bulunamadı")
    return {"ok": True, "team_members": await get_team_members()}


# ---------------- Incident Routes ----------------
def _month_key(date_str: str) -> str:
    """Return YYYY-MM from a YYYY-MM-DD string. Falls back to current UTC month."""
    if date_str and len(date_str) >= 7:
        return date_str[:7]
    return datetime.now(timezone.utc).strftime("%Y-%m")


def _incident_month_query(month: str) -> dict:
    """Match by date prefix; also include undated records filed under that month."""
    return {"$or": [
        {"date": {"$regex": f"^{re.escape(month)}"}},
        {"date": {"$in": ["", None]}, "month": month},
    ]}


_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _list_query(q: Optional[str], fields: List[str], date_from: Optional[str] = None, date_to: Optional[str] = None,
                date_field: str = "date") -> dict:
    """The search box and the date range of the list screens: `q` matches any of `fields`
    (case-insensitive, as plain text), the dates are YYYY-MM-DD and both ends are included."""
    flt: dict = {}
    for v in (date_from, date_to):
        if v and not _DAY_RE.match(v):
            raise HTTPException(status_code=400, detail="Tarih YYYY-AA-GG biçiminde olmalı")
    if date_from or date_to:
        flt[date_field] = {k: v for k, v in (("$gte", date_from), ("$lte", date_to)) if v}
    if q and q.strip():
        rx = {"$regex": re.escape(q.strip()), "$options": "i"}
        flt["$or"] = [{name: rx} for name in fields]
    return flt


INCIDENT_SEARCH = ["subject", "location", "explanation", "team_member", "created_by", "correct", "date"]


@api.get("/incidents")
async def list_incidents(month: Optional[str] = None, q: Optional[str] = Query(None, max_length=200),
                         date_from: Optional[str] = None, date_to: Optional[str] = None,
                         current=Depends(get_current_user)):
    """A month, or a date range (which then replaces the month); `q` searches within it."""
    query = _list_query(q, INCIDENT_SEARCH, date_from, date_to)
    if month and not (date_from or date_to):
        query = {"$and": [_incident_month_query(month), query]} if query else _incident_month_query(month)
    rows = await db.incidents.find(query, {"_id": 0}).sort([("date", -1), ("report_no", -1)] if (date_from or date_to)
                                                          else [("report_no", -1)]).to_list(5000)
    return rows


@api.get("/incidents/months")
async def list_incident_months(current=Depends(get_current_user)):
    # Every incident stores its YYYY-MM "month" (derived from the date, or the
    # creation month for undated records), so it is the grouping key.
    pipeline = [
        {"$match": {"month": {"$nin": ["", None]}}},
        {"$group": {"_id": "$month", "count": {"$sum": 1}}},
        {"$sort": {"_id": -1}},
    ]
    rows = await db.incidents.aggregate(pipeline).to_list(500)
    return [{"month": r["_id"], "count": r["count"]} for r in rows if r["_id"]]


@api.post("/incidents")
async def create_incident(body: IncidentCreate, current=Depends(get_current_user)):
    mkey = _month_key(body.date)
    counter = await db.counters.find_one_and_update(
        {"_id": f"incident:{mkey}"},
        {"$inc": {"seq": 1}},
        upsert=True,
        return_document=True,
    )
    seq = counter["seq"] if counter else 1
    report = IncidentReport(
        report_no=seq,
        created_by=current.get("username", ""),
        **body.model_dump(),
    )
    doc = report.model_dump()
    doc["month"] = mkey
    await db.incidents.insert_one(doc.copy())
    await audit("incident", doc["id"], "create", current, f"#{seq} · {doc.get('date', '')}")
    return clean(doc)


@api.get("/incidents/monthly-excel")
async def incidents_monthly_excel(month: str, current=Depends(get_current_user)):
    rows = await db.incidents.find(_incident_month_query(month), {"_id": 0}).sort("report_no", 1).to_list(2000)
    data = await _pdf(export_incidents_monthly_pdf, month, rows)
    return StreamingResponse(
        BytesIO(data),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="incidents_{month}.pdf"'},
    )


@api.get("/incidents/{rid}")
async def get_incident(rid: str, current=Depends(get_current_user)):
    row = await db.incidents.find_one({"id": rid}, {"_id": 0})
    if not row:
        raise HTTPException(status_code=404, detail="Not found")
    return row


@api.put("/incidents/{rid}")
async def update_incident(rid: str, body: IncidentCreate, current=Depends(get_current_user)):
    existing = await db.incidents.find_one({"id": rid})
    if not existing:
        raise HTTPException(status_code=404, detail="Not found")
    updates = body.model_dump()
    updates["month"] = _month_key(body.date)
    await db.incidents.update_one({"id": rid}, {"$set": updates})
    row = await db.incidents.find_one({"id": rid}, {"_id": 0})
    await audit("incident", rid, "update", current, f"#{existing.get('report_no', '')} · {row.get('date', '')}", existing, updates)
    return row


@api.delete("/incidents/{rid}")
async def delete_incident(rid: str, current=Depends(get_current_user)):
    require_admin(current)
    existing = await db.incidents.find_one({"id": rid}, {"_id": 0})
    if not existing:
        raise HTTPException(status_code=404, detail="Not found")
    await db.incidents.delete_one({"id": rid})
    await audit("incident", rid, "delete", current, f"#{existing.get('report_no', '')} · {existing.get('date', '')}")
    return {"ok": True}


# PDF and e-mail copies of photos, kept within a 64 MB budget (the originals are never cached).
_PHOTO_CACHE = photos.ByteCache(64 * 1024 * 1024)
# At most two PDFs are built at the same time; the others wait instead of exhausting memory.
PDF_SLOTS = asyncio.Semaphore(2)


async def _pdf(fn, *args):
    async with PDF_SLOTS:
        return await asyncio.to_thread(fn, *args)


def _pdf_copy_from_file(path: Path) -> bytes:
    """Reads an original photo and returns its PDF-sized JPEG copy (the original file is only read)."""
    return photos.pdf_jpeg(path.read_bytes())


async def _load_incident_images(image_ids: List[str]) -> List[tuple]:
    """PDF-sized copies of the photos, for embedding in PDFs and e-mail attachments."""
    if not image_ids:
        return []
    records = await db.files.find({"id": {"$in": image_ids}, "is_deleted": False}, {"_id": 0}).to_list(None)
    by_id = {r["id"]: r for r in records}

    async def one(fid):
        record = by_id.get(fid)
        if not record:
            return None
        cached = _PHOTO_CACHE.get(fid)
        if cached is not None:
            return cached
        try:
            data = await asyncio.to_thread(_pdf_copy_from_file, _storage_file(record["storage_path"]))
            item = (record.get("original_filename") or f"{fid}.bin", data, "image/jpeg")
            _PHOTO_CACHE.put(fid, item)
            return item
        except Exception as e:
            logger.warning(f"Could not load image {fid}: {e}")
            return None

    return [r for r in await asyncio.gather(*[one(f) for f in image_ids]) if r]


@api.get("/incidents/{rid}/excel")
async def incident_excel(rid: str, current=Depends(get_current_user)):
    row = await db.incidents.find_one({"id": rid}, {"_id": 0})
    if not row:
        raise HTTPException(status_code=404, detail="Not found")
    imgs = await _load_incident_images(row.get("images") or [])
    data = await _pdf(export_incident_pdf, row, [(n, b) for (n, b, _ct) in imgs])
    return StreamingResponse(
        BytesIO(data),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="incident_{row.get("report_no", "")}.pdf"'},
    )


# ---------------- Cash Count Routes ----------------
@api.get("/cashcounts")
async def list_cash(month: Optional[str] = None, full: bool = False, q: Optional[str] = Query(None, max_length=200),
                    date_from: Optional[str] = None, date_to: Optional[str] = None, current=Depends(get_current_user)):
    query = _list_query(q, ["date", "notes", "created_by"], date_from, date_to)
    if month and not (date_from or date_to):
        query["date"] = {"$regex": f"^{re.escape(month)}"}
    proj = {"_id": 0} if full and month else {"_id": 0, "tables": 0}
    rows = await db.cash_counts.find(query, proj).sort("date", -1).to_list(1000)
    return rows


class VisitorBody(BaseModel):
    count: int = Field(0, ge=0)


@api.get("/visitors")
async def list_visitors(month: Optional[str] = None, date_from: Optional[str] = None, date_to: Optional[str] = None,
                        current=Depends(get_current_user)):
    if not month and not (date_from or date_to):
        raise HTTPException(status_code=400, detail="Ay ya da tarih aralığı gerekli")
    query = _list_query(None, [], date_from, date_to) if (date_from or date_to) else {"date": {"$regex": f"^{re.escape(month)}"}}
    return await db.visitors.find(query, {"_id": 0}).sort("date", 1).to_list(1000)


@api.put("/visitors/{date}")
async def set_visitors(date: str, body: VisitorBody, current=Depends(get_current_user)):
    try:
        datetime.strptime(date, "%Y-%m-%d")
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date")
    doc = {"date": date, "count": body.count, "updated_by": current.get("username", ""),
           "updated_at": datetime.now(timezone.utc).isoformat()}
    await db.visitors.update_one({"date": date}, {"$set": doc}, upsert=True)
    return doc


class VisitorPdfBody(BaseModel):
    month: str
    rows: List[dict] = []
    summary: dict = {}


@api.post("/visitors/pdf")
async def visitors_pdf(body: VisitorPdfBody, current=Depends(get_current_user)):
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", body.month or ""):
        raise HTTPException(status_code=400, detail="Invalid month")
    data = await _pdf(export_visitors_pdf, body.month, body.rows, body.summary)
    return StreamingResponse(BytesIO(data), media_type="application/pdf",
                             headers={"Content-Disposition": f'attachment; filename="player_visit_{body.month}.pdf"'})


@api.get("/cashcounts/months")
async def list_cash_months(current=Depends(get_current_user)):
    pipeline = [
        {"$match": {"date": {"$ne": ""}}},
        {"$group": {"_id": {"$substr": ["$date", 0, 7]}, "count": {"$sum": 1}}},
        {"$sort": {"_id": -1}},
    ]
    rows = await db.cash_counts.aggregate(pipeline).to_list(500)
    return [{"month": r["_id"], "count": r["count"]} for r in rows if r["_id"]]


@api.get("/cashcounts/monthly-excel")
async def cashcounts_monthly_excel(month: str, current=Depends(get_current_user)):
    rows = await db.cash_counts.find({"date": {"$regex": f"^{re.escape(month)}"}}, {"_id": 0}).sort("date", 1).to_list(1000)
    data = await _pdf(export_cash_monthly_pdf, month, rows)
    return StreamingResponse(
        BytesIO(data),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="cashcount_{month}.pdf"'},
    )


@api.post("/cashcounts")
async def create_cash(body: CashCountCreate, current=Depends(get_current_user)):
    session = CashCountSession(created_by=current.get("username", ""), **body.model_dump())
    doc = session.model_dump()
    await db.cash_counts.insert_one(doc.copy())
    await audit("cashcount", doc["id"], "create", current, doc.get("date", ""))
    return clean(doc)


@api.get("/cashcounts/{rid}")
async def get_cash(rid: str, current=Depends(get_current_user)):
    row = await db.cash_counts.find_one({"id": rid}, {"_id": 0})
    if not row:
        raise HTTPException(status_code=404, detail="Not found")
    return row


@api.put("/cashcounts/{rid}")
async def update_cash(rid: str, body: CashCountCreate, current=Depends(get_current_user)):
    existing = await db.cash_counts.find_one({"id": rid})
    if not existing:
        raise HTTPException(status_code=404, detail="Not found")
    updates = body.model_dump()
    await db.cash_counts.update_one({"id": rid}, {"$set": updates})
    row = await db.cash_counts.find_one({"id": rid}, {"_id": 0})
    await audit("cashcount", rid, "update", current, row.get("date", ""), existing, updates)
    return row


@api.delete("/cashcounts/{rid}")
async def delete_cash(rid: str, current=Depends(get_current_user)):
    require_admin(current)
    existing = await db.cash_counts.find_one({"id": rid}, {"_id": 0})
    if not existing:
        raise HTTPException(status_code=404, detail="Not found")
    await db.cash_counts.delete_one({"id": rid})
    await audit("cashcount", rid, "delete", current, existing.get("date", ""))
    return {"ok": True}


@api.get("/cashcounts/{rid}/excel")
async def cash_excel(rid: str, current=Depends(get_current_user)):
    row = await db.cash_counts.find_one({"id": rid}, {"_id": 0})
    if not row:
        raise HTTPException(status_code=404, detail="Not found")
    data = await _pdf(export_cash_pdf, row)
    return StreamingResponse(
        BytesIO(data),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="cash_count_{row.get("date", "")}.pdf"'},
    )


# ---------------- Tip Count Routes ----------------
@api.get("/tipcounts")
async def list_tip(month: Optional[str] = None, q: Optional[str] = Query(None, max_length=200),
                   date_from: Optional[str] = None, date_to: Optional[str] = None, current=Depends(get_current_user)):
    query = _list_query(q, ["date", "notes", "created_by", "items.name"], date_from, date_to)
    if month and not (date_from or date_to):
        query["date"] = {"$regex": f"^{re.escape(month)}"}
    rows = await db.tip_counts.find(query, {"_id": 0}).sort("date", -1).to_list(1000)
    return rows


@api.get("/tipcounts/months")
async def list_tip_months(current=Depends(get_current_user)):
    pipeline = [
        {"$match": {"date": {"$ne": ""}}},
        {"$group": {"_id": {"$substr": ["$date", 0, 7]}, "count": {"$sum": 1}}},
        {"$sort": {"_id": -1}},
    ]
    rows = await db.tip_counts.aggregate(pipeline).to_list(500)
    return [{"month": r["_id"], "count": r["count"]} for r in rows if r["_id"]]


@api.get("/tipcounts/monthly-excel")
async def tipcounts_monthly_excel(month: str, current=Depends(get_current_user)):
    rows = await db.tip_counts.find({"date": {"$regex": f"^{re.escape(month)}"}}, {"_id": 0}).sort("date", 1).to_list(1000)
    data = await _pdf(export_tip_monthly_pdf, month, rows)
    return StreamingResponse(
        BytesIO(data),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="tipcount_{month}.pdf"'},
    )


@api.post("/tipcounts")
async def create_tip(body: TipCountCreate, current=Depends(get_current_user)):
    session = TipCountSession(created_by=current.get("username", ""), **body.model_dump())
    doc = session.model_dump()
    await db.tip_counts.insert_one(doc.copy())
    await audit("tipcount", doc["id"], "create", current, doc.get("date", ""))
    return clean(doc)


@api.get("/tipcounts/{rid}")
async def get_tip(rid: str, current=Depends(get_current_user)):
    row = await db.tip_counts.find_one({"id": rid}, {"_id": 0})
    if not row:
        raise HTTPException(status_code=404, detail="Not found")
    return row


@api.put("/tipcounts/{rid}")
async def update_tip(rid: str, body: TipCountCreate, current=Depends(get_current_user)):
    existing = await db.tip_counts.find_one({"id": rid})
    if not existing:
        raise HTTPException(status_code=404, detail="Not found")
    updates = body.model_dump()
    await db.tip_counts.update_one({"id": rid}, {"$set": updates})
    row = await db.tip_counts.find_one({"id": rid}, {"_id": 0})
    await audit("tipcount", rid, "update", current, row.get("date", ""), existing, updates)
    return row


@api.delete("/tipcounts/{rid}")
async def delete_tip(rid: str, current=Depends(get_current_user)):
    require_admin(current)
    existing = await db.tip_counts.find_one({"id": rid}, {"_id": 0})
    if not existing:
        raise HTTPException(status_code=404, detail="Not found")
    await db.tip_counts.delete_one({"id": rid})
    await audit("tipcount", rid, "delete", current, existing.get("date", ""))
    return {"ok": True}


@api.get("/tipcounts/{rid}/excel")
async def tip_excel(rid: str, current=Depends(get_current_user)):
    row = await db.tip_counts.find_one({"id": rid}, {"_id": 0})
    if not row:
        raise HTTPException(status_code=404, detail="Not found")
    data = await _pdf(export_tip_pdf, row)
    return StreamingResponse(
        BytesIO(data),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="tip_count_{row.get("date", "")}.pdf"'},
    )


# ---------------- Blacklist Routes ----------------
class BlacklistGuest(BaseModel):
    name: str = ""
    guest_id: str = ""


class BlacklistEntry(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    details_no: int = 0  # per-month sequential number (G14 in Excel)
    month: str = ""
    location: str = ""
    date: str = ""
    subject: str = ""
    karar: str = ""
    talep_eden: str = ""  # Requester (Surveillance Team Member initials)
    hazirlayan: str = ""  # Prepared by (bottom signature)
    guests: List[BlacklistGuest] = Field(default_factory=list)  # up to 3
    explanation: str = ""
    images: List[str] = Field(default_factory=list)
    created_by: str = ""
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class BlacklistCreate(BaseModel):
    location: str = ""
    date: str = ""
    subject: str = ""
    karar: str = ""
    talep_eden: str = ""
    hazirlayan: str = ""
    guests: List[BlacklistGuest] = Field(default_factory=list)
    explanation: str = ""
    images: List[str] = Field(default_factory=list)


@api.get("/blacklist")
async def list_blacklist(
    response: Response,
    month: Optional[str] = None,
    q: Optional[str] = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(200, ge=1, le=1000),
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    current=Depends(get_current_user),
):
    query = _list_query(None, [], date_from, date_to)
    if month and not (date_from or date_to):
        query["date"] = {"$regex": f"^{re.escape(month)}"}
    if q:
        # Global search across guests, subject, location, karar, talep_eden, explanation
        esc = {"$regex": re.escape(q), "$options": "i"}
        query["$or"] = [
            {"guests.name": esc},
            {"guests.guest_id": esc},
            {"subject": esc},
            {"location": esc},
            {"karar": esc},
            {"talep_eden": esc},
            {"explanation": esc},
        ]
    skip, limit = _page_params(skip, limit)
    response.headers["X-Total-Count"] = str(await db.blacklist.count_documents(query))
    return await db.blacklist.find(query, {"_id": 0}).sort([("date", -1), ("details_no", -1)]).skip(skip).limit(limit).to_list(limit)


@api.get("/blacklist/search")
async def search_blacklist(q: str, current=Depends(get_current_user)):
    """Global search across ALL months - returns matches with their month info."""
    if not q or len(q.strip()) < 2:
        return []
    esc = {"$regex": re.escape(q.strip()), "$options": "i"}
    rows = await db.blacklist.find(
        {"$or": [
            {"guests.name": esc},
            {"guests.guest_id": esc},
            {"subject": esc},
            {"location": esc},
            {"karar": esc},
            {"talep_eden": esc},
            {"explanation": esc},
        ]},
        {"_id": 0},
    ).sort([("date", -1)]).to_list(500)
    return rows


@api.get("/blacklist/months")
async def list_blacklist_months(current=Depends(get_current_user)):
    pipeline = [
        {"$match": {"date": {"$ne": ""}}},
        {"$group": {"_id": {"$substr": ["$date", 0, 7]}, "count": {"$sum": 1}}},
        {"$sort": {"_id": -1}},
    ]
    rows = await db.blacklist.aggregate(pipeline).to_list(500)
    return [{"month": r["_id"], "count": r["count"]} for r in rows if r["_id"]]


@api.post("/blacklist")
async def create_blacklist(body: BlacklistCreate, current=Depends(get_current_user)):
    mkey = _month_key(body.date)
    # Global continuous counter — numbers never reset per month
    counter = await db.counters.find_one_and_update(
        {"_id": "blacklist"},
        {"$inc": {"seq": 1}},
        upsert=True,
        return_document=True,
    )
    seq = counter["seq"] if counter else 1
    entry = BlacklistEntry(
        details_no=seq,
        month=mkey,
        created_by=current.get("username", ""),
        **body.model_dump(),
    )
    doc = entry.model_dump()
    await db.blacklist.insert_one(doc.copy())
    await audit("blacklist", doc["id"], "create", current, f"#{seq} · {doc.get('date', '')}")
    return clean(doc)


@api.get("/blacklist/{rid}")
async def get_blacklist(rid: str, current=Depends(get_current_user)):
    row = await db.blacklist.find_one({"id": rid}, {"_id": 0})
    if not row:
        raise HTTPException(status_code=404, detail="Not found")
    return row


@api.get("/blacklist/{rid}/pdf")
async def blacklist_pdf(rid: str, current=Depends(get_current_user)):
    row = await db.blacklist.find_one({"id": rid}, {"_id": 0})
    if not row:
        raise HTTPException(status_code=404, detail="Not found")
    imgs = await _load_incident_images(row.get("images") or [])
    data = await _pdf(export_blacklist_pdf, row, [(n, b) for (n, b, _ct) in imgs])
    return StreamingResponse(
        BytesIO(data),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="blacklist_{row.get("details_no", "")}.pdf"'},
    )


@api.put("/blacklist/{rid}")
async def update_blacklist(rid: str, body: BlacklistCreate, current=Depends(get_current_user)):
    existing = await db.blacklist.find_one({"id": rid})
    if not existing:
        raise HTTPException(status_code=404, detail="Not found")
    updates = body.model_dump()
    updates["month"] = _month_key(body.date)
    await db.blacklist.update_one({"id": rid}, {"$set": updates})
    row = await db.blacklist.find_one({"id": rid}, {"_id": 0})
    await audit("blacklist", rid, "update", current, f"#{existing.get('details_no', '')} · {row.get('date', '')}", existing, updates)
    return row


@api.delete("/blacklist/{rid}")
async def delete_blacklist(rid: str, current=Depends(get_current_user)):
    require_admin(current)
    existing = await db.blacklist.find_one({"id": rid}, {"_id": 0})
    if not existing:
        raise HTTPException(status_code=404, detail="Not found")
    await db.blacklist.delete_one({"id": rid})
    await audit("blacklist", rid, "delete", current, f"#{existing.get('details_no', '')} · {existing.get('date', '')}")
    return {"ok": True}


# ---------------- Dealer Evaluation Routes ----------------
# Replicates "Dealer Performans 2024 MASTER.xlsx" (sheet "Points"): three game blocks
# (BlackJack / Card Game / Roulette), 25 rows each: count (box/oyuncu), spin/el, giriş, çıkış.
# Aktif süre, Point and the 1–8 summary are computed on the client (lib/dealerCalc.js).
DEALER_GAMES = ("blackjack", "card", "roulette")
DEALER_ROWS = 25
_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _num_or_none(v):
    if v in (None, ""):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return int(f) if f.is_integer() else f


def _clean_dealer_games(games: dict) -> dict:
    out = {}
    for key in DEALER_GAMES:
        rows = (games or {}).get(key) or []
        clean_rows = []
        for r in list(rows)[:DEALER_ROWS]:
            r = r if isinstance(r, dict) else {}
            start, end = str(r.get("start") or ""), str(r.get("end") or "")
            clean_rows.append({
                "count": _num_or_none(r.get("count")),
                "spins": _num_or_none(r.get("spins")),
                "start": start if _HHMM.match(start) else "",
                "end": end if _HHMM.match(end) else "",
            })
        out[key] = clean_rows
    return out


class DealerEvalCreate(BaseModel):
    date: str = ""
    dealer: str = ""
    evaluator: str = ""
    notes: str = ""
    games: dict = Field(default_factory=dict)


def _dealer_label(doc: dict) -> str:
    return f"{doc.get('dealer', '') or '—'} · {doc.get('date', '')}"


@api.get("/dealer-evals")
async def list_dealer_evals(month: Optional[str] = None, dealer: Optional[str] = None,
                            q: Optional[str] = Query(None, max_length=200), date_from: Optional[str] = None,
                            date_to: Optional[str] = None, current=Depends(get_current_user)):
    query: dict = _list_query(q, ["dealer", "evaluator", "notes", "created_by", "date"], date_from, date_to)
    if month and not (date_from or date_to):
        query["date"] = {"$regex": f"^{re.escape(month)}"}
    if dealer:
        query["dealer"] = {"$regex": re.escape(dealer), "$options": "i"}
    return await db.dealer_evals.find(query, {"_id": 0}).sort([("date", -1), ("created_at", -1)]).to_list(2000)


@api.get("/dealer-evals/months")
async def list_dealer_eval_months(current=Depends(get_current_user)):
    pipeline = [
        {"$match": {"date": {"$ne": ""}}},
        {"$group": {"_id": {"$substr": ["$date", 0, 7]}, "count": {"$sum": 1}}},
        {"$sort": {"_id": -1}},
    ]
    rows = await db.dealer_evals.aggregate(pipeline).to_list(500)
    return [{"month": r["_id"], "count": r["count"]} for r in rows if r["_id"]]


@api.post("/dealer-evals")
async def create_dealer_eval(body: DealerEvalCreate, current=Depends(get_current_user)):
    doc = body.model_dump()
    doc["games"] = _clean_dealer_games(body.games)
    doc.update({
        "id": str(uuid.uuid4()),
        "created_by": current.get("username", ""),
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    await db.dealer_evals.insert_one(doc.copy())
    await audit("dealereval", doc["id"], "create", current, _dealer_label(doc))
    return clean(doc)


@api.get("/dealer-evals/{rid}")
async def get_dealer_eval(rid: str, current=Depends(get_current_user)):
    row = await db.dealer_evals.find_one({"id": rid}, {"_id": 0})
    if not row:
        raise HTTPException(status_code=404, detail="Not found")
    return row


@api.get("/dealer-evals/{rid}/pdf")
async def dealer_eval_pdf(rid: str, current=Depends(get_current_user)):
    row = await db.dealer_evals.find_one({"id": rid}, {"_id": 0})
    if not row:
        raise HTTPException(status_code=404, detail="Not found")
    data = await _pdf(export_dealer_eval_pdf, row)
    safe_dealer = re.sub(r"[^A-Za-z0-9_-]+", "_", row.get("dealer") or "dealer").strip("_") or "dealer"
    return StreamingResponse(
        BytesIO(data),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="dealer_{safe_dealer}_{row.get("date", "")}.pdf"'},
    )


@api.put("/dealer-evals/{rid}")
async def update_dealer_eval(rid: str, body: DealerEvalCreate, current=Depends(get_current_user)):
    existing = await db.dealer_evals.find_one({"id": rid})
    if not existing:
        raise HTTPException(status_code=404, detail="Not found")
    updates = body.model_dump()
    updates["games"] = _clean_dealer_games(body.games)
    updates["updated_at"] = datetime.now(timezone.utc).isoformat()
    await db.dealer_evals.update_one({"id": rid}, {"$set": updates})
    row = await db.dealer_evals.find_one({"id": rid}, {"_id": 0})
    await audit("dealereval", rid, "update", current, _dealer_label(row), existing, updates)
    return row


@api.delete("/dealer-evals/{rid}")
async def delete_dealer_eval(rid: str, current=Depends(get_current_user)):
    require_admin(current)
    existing = await db.dealer_evals.find_one({"id": rid}, {"_id": 0})
    if not existing:
        raise HTTPException(status_code=404, detail="Not found")
    await db.dealer_evals.delete_one({"id": rid})
    await audit("dealereval", rid, "delete", current, _dealer_label(existing))
    return {"ok": True}


# ---------------- Manager Takip (giriş / çıkış saatleri) ----------------
# One document per month: {month, managers:[{id,name}], entries:{<manager id>:{<DD>:{in,out}}}}.
# Durations / totals are computed on the client (lib/managerCalc.js) and in the PDF.
_MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def _check_month(month: str):
    if not _MONTH_RE.match(month or ""):
        raise HTTPException(status_code=400, detail="Geçersiz ay (YYYY-MM)")


def _carried_manager_id(month: str, source: dict) -> str:
    """Id of a manager carried over into a month that has no record yet. It is derived from the
    month and the earlier entry, so the roster shown before the month is saved keeps the same ids
    when the first change saves it (also when two PCs save the same month at once)."""
    key = f"{month}|{source.get('id') or source.get('name', '')}"
    return hashlib.sha256(key.encode()).hexdigest()[:32]


async def _manager_month(month: str) -> dict:
    """The month's record. A month without one is returned as it would start - the latest
    earlier month's roster, no hours - marked saved=False and NOT written: looking at a month
    or printing it never creates a record. The first change saves it (_save_month)."""
    doc = await db.manager_shifts.find_one({"month": month}, {"_id": 0})
    if doc:
        return doc
    prev = await db.manager_shifts.find({"month": {"$lt": month}}, {"_id": 0, "managers": 1}).sort("month", -1).limit(1).to_list(1)
    roster = (prev[0].get("managers") or []) if prev else []
    return {"month": month, "managers": [{"id": _carried_manager_id(month, m), "name": m["name"]} for m in roster],
            "entries": {}, "saved": False}


async def _save_month(doc: dict) -> None:
    """Writes a month that so far was only shown, right before its first change."""
    if doc.get("saved") is not False:
        return
    row = {k: v for k, v in doc.items() if k != "saved"}
    row["created_at"] = datetime.now(timezone.utc).isoformat()
    try:
        await db.manager_shifts.insert_one(row)
    except Exception:
        pass  # saved at the same moment from another PC (month is unique)


class ManagerName(BaseModel):
    name: str


class ManagerOrder(BaseModel):
    ids: List[str]


class ShiftCell(BaseModel):
    manager_id: str
    day: int = Field(ge=1, le=31)
    time_in: str = ""
    time_out: str = ""


@api.get("/manager-shifts/months")
async def manager_shift_months(current=Depends(get_current_user)):
    rows = await db.manager_shifts.find({}, {"_id": 0, "month": 1, "managers": 1}).sort("month", -1).to_list(500)
    return [{"month": r["month"], "count": len(r.get("managers") or [])} for r in rows]


@api.get("/manager-shifts/{month}")
async def get_manager_shifts(month: str, current=Depends(get_current_user)):
    _check_month(month)
    return await _manager_month(month)


@api.post("/manager-shifts/{month}/managers")
async def add_shift_manager(month: str, body: ManagerName, current=Depends(get_current_user)):
    _check_month(month)
    name = " ".join((body.name or "").split()).upper()
    if not name:
        raise HTTPException(status_code=400, detail="İsim boş olamaz")
    doc = await _manager_month(month)
    if any(m["name"] == name for m in doc.get("managers") or []):
        raise HTTPException(status_code=400, detail="Bu manager zaten listede")
    await _save_month(doc)
    await db.manager_shifts.update_one({"month": month}, {"$push": {"managers": {"id": uuid.uuid4().hex, "name": name}}})
    await audit("managershift", month, "create", current, f"{month} · {name} eklendi")
    return await _manager_month(month)


@api.put("/manager-shifts/{month}/order")
async def reorder_shift_managers(month: str, body: ManagerOrder, current=Depends(get_current_user)):
    _check_month(month)
    doc = await _manager_month(month)
    by_id = {m["id"]: m for m in doc.get("managers") or []}
    ordered = [by_id[i] for i in body.ids if i in by_id] + [m for m in doc.get("managers") or [] if m["id"] not in body.ids]
    if ordered == (doc.get("managers") or []):
        return doc  # same order: nothing to save
    await _save_month(doc)
    await db.manager_shifts.update_one({"month": month}, {"$set": {"managers": ordered}})
    return await _manager_month(month)


@api.delete("/manager-shifts/{month}/managers/{mid}")
async def remove_shift_manager(month: str, mid: str, current=Depends(get_current_user)):
    require_admin(current)
    _check_month(month)
    doc = await _manager_month(month)
    m = next((x for x in doc.get("managers") or [] if x["id"] == mid), None)
    if not m:
        raise HTTPException(status_code=404, detail="Bulunamadı")
    await _save_month(doc)
    await db.manager_shifts.update_one({"month": month}, {"$pull": {"managers": {"id": mid}}, "$unset": {f"entries.{mid}": ""}})
    await audit("managershift", month, "delete", current, f"{month} · {m['name']} çıkarıldı")
    return await _manager_month(month)


@api.put("/manager-shifts/{month}/cell")
async def set_shift_cell(month: str, body: ShiftCell, current=Depends(get_current_user)):
    _check_month(month)
    y, mo = map(int, month.split("-"))
    if body.day > calendar.monthrange(y, mo)[1]:
        raise HTTPException(status_code=400, detail="Geçersiz gün")
    for t in (body.time_in, body.time_out):
        if t and not _HHMM.match(t):
            raise HTTPException(status_code=400, detail="Saat SS:DD olmalı")
    doc = await _manager_month(month)
    if not any(m["id"] == body.manager_id for m in doc.get("managers") or []):
        raise HTTPException(status_code=404, detail="Manager bulunamadı")
    key = f"entries.{body.manager_id}.{body.day:02d}"
    if not body.time_in and not body.time_out:
        if doc.get("saved") is not False:  # an unsaved month has nothing to clear
            await db.manager_shifts.update_one({"month": month}, {"$unset": {key: ""}})
    else:
        await _save_month(doc)
        await db.manager_shifts.update_one({"month": month}, {"$set": {key: {
            "in": body.time_in, "out": body.time_out, "by": current.get("username", ""),
            "at": datetime.now(timezone.utc).isoformat(),
        }}})
    return {"ok": True}


@api.get("/manager-shifts/{month}/pdf")
async def manager_shifts_pdf(month: str, current=Depends(get_current_user)):
    _check_month(month)
    doc = await _manager_month(month)
    data = await _pdf(export_manager_shifts_pdf, doc)
    return StreamingResponse(BytesIO(data), media_type="application/pdf",
                             headers={"Content-Disposition": f'attachment; filename="manager_takip_{month}.pdf"'})


# ---------------- CCTV Log Routes ----------------
class LogEntry(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    date: str = ""  # YYYY-MM-DD
    time: str = ""  # HH:MM
    shift: str = ""  # "Morning" | "Afternoon" | "Night"
    location: str = ""
    priority: str = "Normal"  # "Normal" | "Important" | "Urgent"
    message: str = ""
    category: str = "casino"  # "casino" | "hotel" | "player"
    images: List[str] = Field(default_factory=list)
    created_by: str = ""
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_at: Optional[str] = None


class LogCreate(BaseModel):
    date: str = ""
    time: str = ""
    shift: str = ""
    location: str = ""
    priority: str = "Normal"
    message: str = ""
    category: str = "casino"
    images: List[str] = Field(default_factory=list)


def _page_params(skip: int, limit: int):
    return max(0, skip), max(1, min(limit, 1000))


@api.get("/logs")
async def list_logs(
    response: Response,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    shift: Optional[str] = None,
    author: Optional[str] = None,
    category: Optional[str] = None,
    q: Optional[str] = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(200, ge=1, le=1000),
    current=Depends(get_current_user),
):
    """One page of log entries, newest first. X-Total-Count holds the number of matches.
    `q` searches message, location, author and date (case-insensitive)."""
    flt: dict = {}
    if date_from or date_to:
        cond: dict = {}
        if date_from:
            cond["$gte"] = date_from
        if date_to:
            cond["$lte"] = date_to
        flt["date"] = cond
    if shift:
        flt["shift"] = shift
    if author:
        flt["created_by"] = author
    if category:
        flt["category"] = category
    if q:
        esc = {"$regex": re.escape(q), "$options": "i"}
        flt["$or"] = [{"message": esc}, {"location": esc}, {"created_by": esc}, {"date": esc}]
    skip, limit = _page_params(skip, limit)
    response.headers["X-Total-Count"] = str(await db.logs.count_documents(flt))
    return await db.logs.find(flt, {"_id": 0}).sort("created_at", -1).skip(skip).limit(limit).to_list(limit)


@api.post("/logs")
async def create_log(body: LogCreate, current=Depends(get_current_user)):
    entry = LogEntry(created_by=current.get("username", ""), **body.model_dump())
    doc = entry.model_dump()
    await db.logs.insert_one(doc.copy())
    await audit("log", doc["id"], "create", current, f"{doc.get('category', '')} · {doc.get('date', '')} {doc.get('time', '')}")
    return clean(doc)


@api.put("/logs/{rid}")
async def update_log(rid: str, body: LogCreate, current=Depends(get_current_user)):
    existing = await db.logs.find_one({"id": rid})
    if not existing:
        raise HTTPException(status_code=404, detail="Not found")
    if existing.get("created_by") != current.get("username") and current.get("role") != "admin":
        raise HTTPException(status_code=403, detail="You can only edit your own logs")
    payload = body.model_dump()
    payload["updated_at"] = datetime.now(timezone.utc).isoformat()
    await db.logs.update_one({"id": rid}, {"$set": payload})
    row = await db.logs.find_one({"id": rid}, {"_id": 0})
    await audit("log", rid, "update", current, f"{row.get('category', '')} · {row.get('date', '')} {row.get('time', '')}", existing, payload)
    return row


@api.delete("/logs/{rid}")
async def delete_log(rid: str, current=Depends(get_current_user)):
    existing = await db.logs.find_one({"id": rid}, {"_id": 0})
    if not existing:
        raise HTTPException(status_code=404, detail="Not found")
    if existing.get("created_by") != current.get("username") and current.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Sadece logu yazan kişi silebilir")
    await db.logs.delete_one({"id": rid})
    await audit("log", rid, "delete", current, f"{existing.get('category', '')} · {existing.get('date', '')} {existing.get('time', '')}")
    return {"ok": True}


@api.get("/audit-logs")
async def list_audit_logs(
    entity: Optional[str] = None,
    action: Optional[str] = None,
    username: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    q: Optional[str] = Query(None, max_length=200),
    skip: int = Query(0, ge=0),
    limit: int = Query(200, ge=1, le=1000),
    response: Response = None,
    current=Depends(get_current_user),
):
    if current.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin only")
    flt: dict = _list_query(q, ["label", "username", "entity", "action"])
    if entity:
        flt["entity"] = entity
    if action:
        flt["action"] = action
    if username:
        flt["username"] = username
    if date_from or date_to:
        cond: dict = {}
        if date_from:
            cond["$gte"] = date_from
        if date_to:
            cond["$lte"] = date_to + "T99"
        flt["at"] = cond
    skip, limit = _page_params(skip, limit)
    if response is not None:
        response.headers["X-Total-Count"] = str(await db.audit_logs.count_documents(flt))
    return await db.audit_logs.find(flt, {"_id": 0}).sort("at", -1).skip(skip).limit(limit).to_list(limit)


@api.get("/audit-logs/verify")
async def audit_chain_status(current=Depends(get_current_user)):
    """Checks the hash chain of the audit trail. Admin only."""
    if current.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin only")
    return await verify_audit_chain()




# ---------------- File Upload / Download Routes ----------------
MAX_UPLOAD_BYTES = 15 * 1024 * 1024


@api.post("/uploads")
async def upload_file(file: UploadFile = File(...), current=Depends(get_current_user)):
    ext = (file.filename or "").rsplit(".", 1)[-1].lower() if "." in (file.filename or "") else "bin"
    if ext not in MIME_TYPES:
        raise HTTPException(status_code=400, detail="Yalnızca resim dosyaları yüklenebilir (jpg, png, webp, gif, heic).")
    content_type = MIME_TYPES[ext]
    file_id = str(uuid.uuid4())
    rel_path = f"{APP_NAME}/uploads/{current.get('id', 'anon')}/{file_id}.{ext}"
    target = _storage_file(rel_path)
    # Copied to disk in chunks: a large photo does not sit in memory, and the copy is
    # written once and never replaced.
    try:
        size, sha256, head = await asyncio.to_thread(photos.stream_to_file, file.file, target, MAX_UPLOAD_BYTES)
    except ValueError:
        raise HTTPException(status_code=413, detail="Dosya çok büyük (en fazla 15 MB).")
    except OSError as e:
        logger.error(f"Storage upload failed: {e}")
        raise HTTPException(status_code=502, detail="Dosya yüklenemedi")
    if size == 0:
        await asyncio.to_thread(target.unlink, True)
        raise HTTPException(status_code=400, detail="Boş dosya")
    if not photos.sniff(head):
        await asyncio.to_thread(target.unlink, True)
        raise HTTPException(status_code=400, detail="Dosya geçerli bir resim değil; uzantısı resim olsa da içeriği resim formatında değil.")

    thumb_path = ""
    thumb = await asyncio.to_thread(photos.make_thumb, target)
    if thumb:
        thumb_path = f"{APP_NAME}/thumbs/{file_id}.jpg"
        await asyncio.to_thread(put_object, thumb_path, thumb, "image/jpeg")

    doc = {
        "id": file_id,
        "storage_path": rel_path,
        "original_filename": file.filename or f"{file_id}.{ext}",
        "content_type": content_type,
        "size": size,
        "sha256": sha256,
        "thumb_path": thumb_path,
        "is_deleted": False,
        "uploaded_by": current.get("username", ""),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.files.insert_one(doc.copy())
    return {
        "id": file_id,
        "filename": doc["original_filename"],
        "content_type": content_type,
        "size": size,
    }


# A photo belongs to the record(s) whose `images` list holds its id. Each owning collection
# maps to the module that governs it.
PHOTO_OWNERS = (("incidents", "incidents"), ("blacklist", "blacklist"), ("cctvlog", "logs"))


async def _photo_owner_modules(file_id: str) -> List[str]:
    owners = []
    for module, collection in PHOTO_OWNERS:
        if await db[collection].find_one({"images": file_id}, {"_id": 1}):
            owners.append(module)
    return owners


async def _thumb_bytes(record: dict):
    """Thumbnail of a photo. Made on first use from the original when it is missing; the original is only read."""
    if record.get("thumb_path"):
        try:
            return (await asyncio.to_thread(get_object, record["thumb_path"]))[0]
        except FileNotFoundError:
            pass
    if record.get("thumb_path") == "":
        return None  # this format has no thumbnail (already tried)
    original = _storage_file(record["storage_path"])
    if not original.is_file():
        return None  # nothing to make a preview from; the record itself is not changed
    thumb = await asyncio.to_thread(photos.make_thumb, original)
    if not thumb:
        await db.files.update_one({"id": record["id"]}, {"$set": {"thumb_path": ""}})
        return None
    thumb_path = f"{APP_NAME}/thumbs/{record['id']}.jpg"
    await asyncio.to_thread(put_object, thumb_path, thumb, "image/jpeg")
    await db.files.update_one({"id": record["id"]}, {"$set": {"thumb_path": thumb_path}})
    return thumb


@api.get("/uploads/{file_id}")
async def download_file(file_id: str, size: Optional[str] = Query(None), current=Depends(get_current_user)):
    """A photo is served only to users who may see the record it is attached to. A photo that
    is not attached to any record yet is visible only to its uploader (and admins). The token
    is accepted in the Authorization header only, never in the URL. The original is streamed
    from disk; `?size=thumb` returns the small preview."""
    record = await db.files.find_one({"id": file_id, "is_deleted": False}, {"_id": 0})
    if not record:
        raise HTTPException(status_code=404, detail="Dosya bulunamadı")
    if current.get("role") != "admin":
        owners = await _photo_owner_modules(file_id)
        if owners:
            if not any(user_allowed(current, m) for m in owners):
                raise HTTPException(status_code=403, detail="Bu fotoğrafın bağlı olduğu modüle erişim yetkiniz yok")
        elif record.get("uploaded_by") != current.get("username"):
            raise HTTPException(status_code=403, detail="Bu fotoğrafa erişim yetkiniz yok")
    if size == "thumb":
        thumb = await _thumb_bytes(record)
        if thumb is not None:
            return Response(content=thumb, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})
    path = _storage_file(record["storage_path"])
    if not path.is_file():
        logger.error(f"Storage file missing for {file_id}")
        raise HTTPException(status_code=502, detail="Dosya alınamadı")
    return FileResponse(
        path,
        media_type=record.get("content_type") or "application/octet-stream",
        headers={"Cache-Control": "private, max-age=3600"},
    )


@api.delete("/uploads/{file_id}")
async def delete_file(file_id: str, current=Depends(get_current_user)):
    record = await db.files.find_one({"id": file_id})
    if not record:
        return {"ok": True}
    if record.get("uploaded_by") != current.get("username") and current.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Yetkisiz")
    await db.files.update_one({"id": file_id}, {"$set": {"is_deleted": True}})
    return {"ok": True}


# ---------------- Email Routes ----------------
class EmailSendRequest(BaseModel):
    to: List[mailer.Address] = Field(..., min_length=1, max_length=20)
    subject: str = Field(..., max_length=200)
    body: str = Field("", max_length=20000)  # plain text body (will be rendered as HTML)
    kind: Optional[str] = None  # "incident" | "cashcount" | "tipcount"
    record_id: Optional[str] = None  # if provided + kind, attach the record's PDF
    cc: Optional[List[mailer.Address]] = Field(None, max_length=20)


def _text_to_html(text: str) -> str:
    safe = (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )
    return (
        '<div style="font-family: ui-monospace, SFMono-Regular, Menlo, monospace; '
        'font-size: 13px; white-space: pre-wrap; line-height: 1.5; color:#0f172a;">'
        f"{safe}</div>"
    )


@api.get("/email/config")
async def email_config(current=Depends(get_current_user)):
    cfg = mailer.config()
    return {"enabled": cfg["enabled"], "sender": cfg["sender"], "transport": cfg["transport"], "problem": cfg["problem"]}


@api.post("/email/send")
async def send_email(body: EmailSendRequest, current=Depends(get_current_user)):
    cfg = mailer.config()
    if not cfg["enabled"]:
        raise HTTPException(status_code=503, detail=cfg["problem"])

    attachments = []
    kind_mod = {"incident": "incidents", "cashcount": "cashcount", "tipcount": "tipcount", "blacklist": "blacklist", "log": "cctvlog"}
    if body.kind and kind_mod.get(body.kind) and not user_allowed(current, kind_mod[body.kind]):
        raise HTTPException(status_code=403, detail="Bu modüle erişim yetkiniz yok")
    if body.kind and body.record_id:
        if body.kind == "incident":
            doc = await db.incidents.find_one({"id": body.record_id}, {"_id": 0})
            if doc:
                imgs = await _load_incident_images(doc.get("images") or [])
                data = await _pdf(export_incident_pdf, doc, [(n, b) for (n, b, _ct) in imgs])
                attachments.append({
                    "filename": f"incident_{doc.get('report_no', '')}.pdf",
                    "content": list(data),
                })
        elif body.kind == "cashcount":
            doc = await db.cash_counts.find_one({"id": body.record_id}, {"_id": 0})
            if doc:
                data = await _pdf(export_cash_pdf, doc)
                attachments.append({
                    "filename": f"cash_count_{doc.get('date', '')}.pdf",
                    "content": list(data),
                })
        elif body.kind == "tipcount":
            doc = await db.tip_counts.find_one({"id": body.record_id}, {"_id": 0})
            if doc:
                data = await _pdf(export_tip_pdf, doc)
                attachments.append({
                    "filename": f"tip_count_{doc.get('date', '')}.pdf",
                    "content": list(data),
                })
        elif body.kind == "blacklist":
            doc = await db.blacklist.find_one({"id": body.record_id}, {"_id": 0})
            if doc:
                imgs = await _load_incident_images(doc.get("images") or [])
                data = await _pdf(export_blacklist_pdf, doc, [(n, b) for (n, b, _ct) in imgs])
                attachments.append({
                    "filename": f"blacklist_{doc.get('details_no', '')}.pdf",
                    "content": list(data),
                })
        elif body.kind == "log":
            doc = await db.logs.find_one({"id": body.record_id}, {"_id": 0})
            if doc:
                imgs = await _load_incident_images(doc.get("images") or [])
                data = await _pdf(export_log_pdf, doc, [(n, b) for (n, b, _ct) in imgs])
                attachments.append({
                    "filename": f"cctv_log_{doc.get('date', '')}.pdf",
                    "content": list(data),
                })

    files = [(a["filename"], bytes(a["content"]), "application/pdf") for a in attachments]
    try:
        result_id = await asyncio.to_thread(mailer.send, [str(x) for x in body.to], body.subject, body.body, files,
                                            [str(x) for x in (body.cc or [])])
    except Exception as e:
        logger.error(f"Mail gönderim hatası: {e}")
        raise HTTPException(status_code=502, detail=f"Mail gönderilemedi: {str(e)[:200]}")
    await db.email_logs.insert_one({
        "id": str(uuid.uuid4()),
        "to": list(body.to),
        "subject": body.subject,
        "kind": body.kind,
        "record_id": body.record_id,
        "sent_by": current.get("username", ""),
        "result_id": result_id,
        "transport": cfg["transport"],
        "sent_at": datetime.now(timezone.utc).isoformat(),
    })
    return {"ok": True, "id": result_id}




# ---------------- Health ----------------
@api.get("/")
async def root():
    return {"status": "ok", "service": "casino-ops", "version": VERSION}


# ---------------- Startup ----------------
DEFAULT_ADMIN_PASSWORD = "admin123"


async def seed_admin():
    admin_username = os.environ.get("ADMIN_USERNAME", "admin").lower()
    admin_password = os.environ.get("ADMIN_PASSWORD", DEFAULT_ADMIN_PASSWORD)
    existing = await db.users.find_one({"username": admin_username})
    if existing is None:
        await db.users.insert_one({
            "id": str(uuid.uuid4()),
            "username": admin_username,
            "name": "Admin",
            "role": "admin",
            "password_hash": hash_password(admin_password),
            # The seed password lives in a config file; it must not stay in use
            "must_change_password": True,
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        logger.info(f"Admin seeded: {admin_username} (password change required on first login)")
    elif not existing.get("must_change_password") and verify_password(DEFAULT_ADMIN_PASSWORD, existing["password_hash"]):
        # Installations that still run on the factory password
        await db.users.update_one({"id": existing["id"]}, {"$set": {"must_change_password": True}})
        logger.warning(f"Admin '{admin_username}' still uses the default password; a change is now required")
    if len(JWT_SECRET) < 32:
        logger.warning("JWT_SECRET is shorter than 32 characters; generate a longer random value")


async def on_startup():
    # Drop legacy email index if exists
    try:
        await db.users.drop_index("email_1")
    except Exception:
        pass
    await db.users.create_index("username", unique=True)
    await db.incidents.create_index("report_no")
    await db.incidents.create_index("date")
    await db.incidents.create_index("month")
    await db.files.create_index("id", unique=True)
    await db.blacklist.create_index("details_no")
    await db.blacklist.create_index("date")
    await db.cash_counts.create_index("id")
    await db.cash_counts.create_index("date")
    await db.tip_counts.create_index("id")
    await db.tip_counts.create_index("date")
    await db.logs.create_index("id")
    await db.logs.create_index([("created_at", -1)])
    await db.incidents.create_index("id")
    await db.blacklist.create_index("id")
    await db.audit_logs.create_index([("at", -1)])
    # One entry per sequence number, also when the console tool writes while the app runs
    await db.audit_logs.create_index("seq", unique=True, sparse=True)
    await db.dealer_evals.create_index("id")
    await db.dealer_evals.create_index("date")
    await db.manager_shifts.create_index("month", unique=True)
    await db.login_attempts.create_index("identifier")
    await sessions.ensure_indexes(db)
    await notes.ensure_indexes(db)
    # Indexes for the lists that grow over time (idempotent; no data is changed)
    await db.logs.create_index([("date", -1), ("shift", 1)])
    await db.logs.create_index("category")
    await db.blacklist.create_index([("date", -1), ("details_no", -1)])
    await db.audit_logs.create_index([("entity", 1), ("at", -1)])
    await db.audit_logs.create_index([("username", 1), ("at", -1)])
    await db.visitors.create_index("date")
    await db.email_logs.create_index([("at", -1)])
    await db.backups.create_index([("created_at", -1)])
    await db.incidents.create_index([("month", 1), ("report_no", -1)])
    await seed_admin()
    mail = mailer.config()
    if mail["enabled"]:
        logger.info(f"Email sending enabled ({mail['transport']}, sender: {mail['sender']})")
    else:
        logger.warning("Email sending disabled: set SMTP_HOST (mail server on the LAN) or RESEND_API_KEY")
    await _migrate_monthly_incidents()
    await _migrate_global_blacklist()
    STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    # Leftovers of package downloads interrupted by a restart
    shutil.rmtree(STORAGE_DIR / APP_NAME / "tmp", ignore_errors=True)
    logger.info(f"File storage: {STORAGE_DIR}")
    if _FRONTEND_INDEX.is_file():
        logger.info(f"Web UI served from {FRONTEND_DIR}")
    else:
        logger.warning(f"Web UI not found at {FRONTEND_DIR}; only the API is available (build the frontend)")
    mirror = backup.mirror_dir()
    if mirror:
        logger.info(f"Backups and photos are also copied to: {mirror}")
    else:
        logger.warning("BACKUP_MIRROR_DIR is not set; backups stay on this disk only")
    await license_manager.load()
    backup_scheduler.start()


async def _migrate_global_blacklist():
    """Renumber all blacklist entries continuously (01, 02, 03…) regardless of month."""
    flag = await db.counters.find_one({"_id": "_migration:blacklist_global_v1"})
    if flag:
        return
    cursor = db.blacklist.find({}, {"_id": 0, "id": 1, "date": 1, "created_at": 1}).sort([("date", 1), ("created_at", 1)])
    ids = [r["id"] async for r in cursor]
    for i, _id in enumerate(ids, start=1):
        await db.blacklist.update_one({"id": _id}, {"$set": {"details_no": i}})
    await db.counters.update_one({"_id": "blacklist"}, {"$set": {"seq": len(ids)}}, upsert=True)
    # Clean up legacy per-month counters
    await db.counters.delete_many({"_id": {"$regex": r"^blacklist:"}})
    await db.counters.insert_one({"_id": "_migration:blacklist_global_v1", "done_at": datetime.now(timezone.utc).isoformat()})
    logger.info(f"Blacklist global numbering migration done — {len(ids)} records")


async def _migrate_monthly_incidents():
    """One-time: re-number existing incidents 01..N within each month and reset counters."""
    flag = await db.counters.find_one({"_id": "_migration:incident_monthly_v1"})
    if flag:
        return
    logger.info("Running monthly incident migration…")
    # Group by month, oldest first
    cursor = db.incidents.find({}, {"_id": 0, "id": 1, "date": 1, "created_at": 1}).sort("created_at", 1)
    by_month: dict = {}
    async for r in cursor:
        mkey = _month_key(r.get("date", ""))
        by_month.setdefault(mkey, []).append(r["id"])
    # Renumber
    for mkey, ids in by_month.items():
        for i, _id in enumerate(ids, start=1):
            await db.incidents.update_one(
                {"id": _id},
                {"$set": {"report_no": i, "month": mkey}},
            )
        # Set per-month counter so new inserts continue from N+1
        await db.counters.update_one(
            {"_id": f"incident:{mkey}"},
            {"$set": {"seq": len(ids)}},
            upsert=True,
        )
    # Remove the legacy global counter to keep things tidy
    await db.counters.delete_one({"_id": "incident"})
    await db.counters.insert_one({"_id": "_migration:incident_monthly_v1", "done_at": datetime.now(timezone.utc).isoformat()})
    logger.info(f"Monthly incident migration done — {sum(len(v) for v in by_month.values())} records across {len(by_month)} month(s)")


async def _incident_stats(year: str, month: Optional[str], current: dict) -> dict:
    if current.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin only")
    if not re.fullmatch(r"\d{4}", year) or (month and not re.fullmatch(r"\d{4}-\d{2}", month)):
        raise HTTPException(status_code=400, detail="Invalid year/month")
    if month and not month.startswith(year):
        raise HTTPException(status_code=400, detail="Month must be within year")
    rows = await db.incidents.find(
        {"date": {"$regex": f"^{re.escape(year)}"}},
        {"_id": 0, "date": 1, "team_member": 1, "subject": 1, "value": 1, "parties": 1},
    ).to_list(20000)
    return compute_incident_stats(rows, year, month)


@api.get("/stats/incidents/years")
async def incident_stat_years(current=Depends(get_current_user)):
    if current.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin only")
    rows = await db.incidents.aggregate([
        {"$match": {"date": {"$ne": ""}}},
        {"$group": {"_id": {"$substr": ["$date", 0, 4]}}},
        {"$sort": {"_id": -1}},
    ]).to_list(100)
    years = [r["_id"] for r in rows if r["_id"]]
    cur = str(datetime.now(timezone.utc).year)
    return years if cur in years else [cur] + years


@api.get("/stats/incidents")
async def incident_stats(year: str, month: Optional[str] = None, current=Depends(get_current_user)):
    return await _incident_stats(year, month, current)


@api.get("/stats/incidents/pdf")
async def incident_stats_pdf(year: str, month: Optional[str] = None, current=Depends(get_current_user)):
    stats = await _incident_stats(year, month, current)
    data = await _pdf(export_incident_stats_pdf, stats)
    return StreamingResponse(
        BytesIO(data),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="incident_stats_{month or year}.pdf"'},
    )


async def on_shutdown():
    await backup_scheduler.stop()
    client.close()


app.include_router(api)
app.include_router(realtime.build_router(db, JWT_SECRET, JWT_ALG, user_allowed))
backup_router, backup_scheduler = backup.build_router(
    db, get_current_user, put_object, get_object, _storage_file, APP_NAME, audit,
    secure_cookie=bool(os.environ.get("SSL_CERTFILE")), storage_dir=STORAGE_DIR)
app.include_router(backup_router)
license_manager = licensing.LicenseManager.from_env(db)
app.include_router(licensing.build_router(license_manager, get_current_user))
app.include_router(notes.build_router(db, get_current_user, audit))


async def _manager_month_pdf(month: str) -> bytes:
    _check_month(month)
    return await _pdf(export_manager_shifts_pdf, await _manager_month(month))


async def _stats_pdf(year: str, month: Optional[str], current: dict) -> bytes:
    return await _pdf(export_incident_stats_pdf, await _incident_stats(year, month, current))


app.include_router(list_reports.build_router(db, get_current_user, user_allowed, audit, manager_pdf=_manager_month_pdf,
                                             stats_pdf=_stats_pdf))

CORS_ORIGINS = [o.strip() for o in os.environ.get("CORS_ORIGINS", "*").split(",") if o.strip()] or ["*"]

# Auth travels in the Authorization header only, so no cookies are involved and
# credentialed CORS is not needed. A plain "*" is therefore safe for LAN setups.
app.add_middleware(
    CORSMiddleware,
    allow_credentials=False,
    allow_origins=["*"] if "*" in CORS_ORIGINS else CORS_ORIGINS,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
    expose_headers=["X-Total-Count"],
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    # Keeps tokens in image URLs from leaking through the Referer header
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    return response


# ---------------- Web UI ----------------
# In production the compiled frontend (frontend/build) is served by this same process,
# so every PC on the LAN opens a single address (e.g. http://192.168.1.50) and no
# separate web server or Node.js is needed. Registered last so /api routes win.
FRONTEND_DIR = Path(os.environ.get("FRONTEND_DIR") or (ROOT_DIR.parent / "frontend" / "build")).resolve()
_FRONTEND_INDEX = FRONTEND_DIR / "index.html"


@app.api_route("/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
async def web_ui(path: str):
    if path == "api" or path.startswith("api/") or not _FRONTEND_INDEX.is_file():
        raise HTTPException(status_code=404, detail="Not found")
    if path:
        target = (FRONTEND_DIR / path).resolve()
        if FRONTEND_DIR in target.parents and target.is_file():
            # Build assets carry a content hash in their name and never change
            cache = "public, max-age=31536000, immutable" if path.startswith("static/") else "public, max-age=3600"
            return FileResponse(target, headers={"Cache-Control": cache})
        if "." in path.rsplit("/", 1)[-1]:
            # A missing file (favicon.ico, old asset): a real 404, not the app page
            raise HTTPException(status_code=404, detail="Not found")
    # Client-side routes (/incidents, /cash-count/…) all load the app shell
    return FileResponse(_FRONTEND_INDEX, headers={"Cache-Control": "no-cache"})
