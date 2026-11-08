from dotenv import load_dotenv
from pathlib import Path

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / ".env")

import os
import re
import uuid
import logging
from contextlib import asynccontextmanager
import asyncio
import base64
import calendar
import bcrypt
import jwt
import resend
from datetime import datetime, timezone, timedelta
from typing import List, Optional, Any

from fastapi import FastAPI, APIRouter, HTTPException, Request, Response, Depends, UploadFile, File, Header, Query
from fastapi.responses import StreamingResponse
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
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
import backup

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


app = FastAPI(title="CCTV Nexus API", version="1.4.0", lifespan=lifespan)
api = APIRouter(prefix="/api")

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


# ---------------- Helpers ----------------
def hash_password(pw: str) -> str:
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode()


def verify_password(pw: str, hashed: str) -> bool:
    return bcrypt.checkpw(pw.encode(), hashed.encode())


def create_access_token(user_id: str, username: str) -> str:
    payload = {
        "sub": user_id, "username": username,
        "exp": datetime.now(timezone.utc) + timedelta(hours=12),
        "iat": int(datetime.now(timezone.utc).timestamp()),
        "type": "access",
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALG)


async def get_current_user(request: Request) -> dict:
    # An explicit Bearer header wins over the session cookie
    auth = request.headers.get("Authorization", "")
    token = auth[7:] if auth.startswith("Bearer ") else request.cookies.get("access_token")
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
        user.pop("_id", None)
        user.pop("password_hash", None)
        user.pop("pw_changed_at", None)
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token")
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
    ("/api/manager-shifts", "manager"),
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


async def audit(entity: str, entity_id: str, action: str, current: dict, label: str = "", before: dict = None, after: dict = None):
    changes = []
    if action == "update" and before is not None and after is not None:
        for k, new in after.items():
            old = before.get(k)
            if k in ("updated_at", "month") or _audit_norm(old) == _audit_norm(new):
                continue
            changes.append({"field": k, "old": _audit_val(old), "new": _audit_val(new)})
        if not changes:
            return
    await db.audit_logs.insert_one({
        "id": str(uuid.uuid4()),
        "entity": entity,
        "entity_id": entity_id,
        "label": label,
        "action": action,
        "username": current.get("username", ""),
        "at": datetime.now(timezone.utc).isoformat(),
        "changes": changes,
    })



def set_auth_cookie(response: Response, token: str):
    response.set_cookie(
        key="access_token", value=token, httponly=True,
        secure=True, samesite="none", max_age=43200, path="/",
    )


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
async def login(body: LoginRequest, request: Request, response: Response):
    username = body.username.strip().lower()
    # Lock per username + client IP so a third party cannot lock out a user from another PC
    client_ip = request.client.host if request.client else "unknown"
    ident = f"user:{username}:{client_ip}"
    now = datetime.now(timezone.utc)
    att = await db.login_attempts.find_one({"identifier": ident})
    if att and att.get("locked_until") and att["locked_until"] > now.isoformat():
        raise HTTPException(status_code=429, detail="Çok fazla hatalı deneme. 15 dakika sonra tekrar deneyin.")
    user = await db.users.find_one({"username": username})
    if not user or not verify_password(body.password, user["password_hash"]):
        fails = (att or {}).get("count", 0) + 1
        upd = {"count": fails}
        if fails >= 5:
            upd = {"count": 0, "locked_until": (now + timedelta(minutes=15)).isoformat()}
        await db.login_attempts.update_one({"identifier": ident}, {"$set": upd}, upsert=True)
        raise HTTPException(status_code=401, detail="Invalid username or password")
    await db.login_attempts.delete_one({"identifier": ident})
    token = create_access_token(user["id"], user["username"])
    set_auth_cookie(response, token)
    return {
        "id": user["id"], "username": user["username"],
        "name": user.get("name", ""), "role": user.get("role", "user"),
        "modules": user_modules(user),
        "token": token,
    }


@api.post("/auth/register")
async def register(body: RegisterRequest, response: Response, current=Depends(get_current_user)):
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
    doc = {
        "id": str(uuid.uuid4()),
        "username": username,
        "name": body.name or username,
        "role": body.role,
        "password_hash": hash_password(body.password),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.users.insert_one(doc)
    return {"id": doc["id"], "username": doc["username"], "name": doc["name"], "role": doc["role"]}


@api.post("/auth/logout")
async def logout(response: Response):
    response.delete_cookie("access_token", path="/")
    return {"ok": True}


@api.get("/auth/me")
async def me(current=Depends(get_current_user)):
    return current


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
    return {"ok": True}


class ModulesUpdate(BaseModel):
    modules: List[str]


class PasswordChange(BaseModel):
    current_password: str
    new_password: str


class PasswordReset(BaseModel):
    new_password: str


def _check_new_password(pw: str):
    if len(pw or "") < 6:
        raise HTTPException(status_code=400, detail="Yeni şifre en az 6 karakter olmalı")


@api.post("/auth/change-password")
async def change_password(body: PasswordChange, response: Response, current=Depends(get_current_user)):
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
    _check_new_password(body.new_password)
    await db.login_attempts.delete_one({"identifier": ident})
    changed = int(now.timestamp())
    await db.users.update_one({"id": current["id"]}, {"$set": {"password_hash": hash_password(body.new_password), "pw_changed_at": changed}})
    await audit("user", current["id"], "update", current, f"{current.get('username')} şifre", {"password": "***"}, {"password": "değiştirildi"})
    token = create_access_token(current["id"], current["username"])
    set_auth_cookie(response, token)
    return {"ok": True, "token": token}


@api.put("/auth/users/{user_id}/password")
async def reset_user_password(user_id: str, body: PasswordReset, current=Depends(get_current_user)):
    if current.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Yetkisiz")
    _check_new_password(body.new_password)
    target = await db.users.find_one({"id": user_id}, {"_id": 0, "username": 1})
    if not target:
        raise HTTPException(status_code=404, detail="Kullanıcı bulunamadı")
    await db.users.update_one({"id": user_id}, {"$set": {"password_hash": hash_password(body.new_password), "pw_changed_at": int(datetime.now(timezone.utc).timestamp())}})
    uname = re.escape(target["username"])
    await db.login_attempts.delete_many({"identifier": {"$regex": f"^user:{uname}(:|$)"}})
    await audit("user", user_id, "update", current, f"{target['username']} şifre", {"password": "***"}, {"password": "admin sıfırladı"})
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


@api.get("/incidents")
async def list_incidents(month: Optional[str] = None, current=Depends(get_current_user)):
    query = _incident_month_query(month) if month else {}
    rows = await db.incidents.find(query, {"_id": 0}).sort("report_no", -1).to_list(2000)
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
    data = await asyncio.to_thread(export_incidents_monthly_pdf, month, rows)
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


_IMG_CACHE: dict = {}


async def _load_incident_images(image_ids: List[str]) -> List[tuple]:
    """Fetch image bytes in parallel for embedding in PDF / attaching to email."""
    if not image_ids:
        return []
    records = await db.files.find({"id": {"$in": image_ids}, "is_deleted": False}, {"_id": 0}).to_list(None)
    by_id = {r["id"]: r for r in records}

    async def one(fid):
        record = by_id.get(fid)
        if not record:
            return None
        if fid in _IMG_CACHE:
            return _IMG_CACHE[fid]
        try:
            data, _ct = await asyncio.to_thread(get_object, record["storage_path"])
            item = (record.get("original_filename") or f"{fid}.bin", data, record.get("content_type") or "application/octet-stream")
            if len(_IMG_CACHE) > 100:
                _IMG_CACHE.pop(next(iter(_IMG_CACHE)))
            _IMG_CACHE[fid] = item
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
    data = await asyncio.to_thread(export_incident_pdf, row, [(n, b) for (n, b, _ct) in imgs])
    return StreamingResponse(
        BytesIO(data),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="incident_{row.get("report_no", "")}.pdf"'},
    )


# ---------------- Cash Count Routes ----------------
@api.get("/cashcounts")
async def list_cash(month: Optional[str] = None, full: bool = False, current=Depends(get_current_user)):
    query = {}
    if month:
        query["date"] = {"$regex": f"^{re.escape(month)}"}
    proj = {"_id": 0} if full and month else {"_id": 0, "tables": 0}
    rows = await db.cash_counts.find(query, proj).sort("date", -1).to_list(1000)
    return rows


class VisitorBody(BaseModel):
    count: int = Field(0, ge=0)


@api.get("/visitors")
async def list_visitors(month: str, current=Depends(get_current_user)):
    return await db.visitors.find({"date": {"$regex": f"^{re.escape(month)}"}}, {"_id": 0}).to_list(100)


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
    data = await asyncio.to_thread(export_visitors_pdf, body.month, body.rows, body.summary)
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
    data = await asyncio.to_thread(export_cash_monthly_pdf, month, rows)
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
    data = await asyncio.to_thread(export_cash_pdf, row)
    return StreamingResponse(
        BytesIO(data),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="cash_count_{row.get("date", "")}.pdf"'},
    )


# ---------------- Tip Count Routes ----------------
@api.get("/tipcounts")
async def list_tip(month: Optional[str] = None, current=Depends(get_current_user)):
    query = {}
    if month:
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
    data = await asyncio.to_thread(export_tip_monthly_pdf, month, rows)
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
    data = await asyncio.to_thread(export_tip_pdf, row)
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
    month: Optional[str] = None,
    q: Optional[str] = None,
    current=Depends(get_current_user),
):
    query = {}
    if month:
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
    rows = await db.blacklist.find(query, {"_id": 0}).sort([("date", -1), ("details_no", -1)]).to_list(2000)
    return rows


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
    data = await asyncio.to_thread(export_blacklist_pdf, row, [(n, b) for (n, b, _ct) in imgs])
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
async def list_dealer_evals(month: Optional[str] = None, dealer: Optional[str] = None, current=Depends(get_current_user)):
    query: dict = {}
    if month:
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
    data = await asyncio.to_thread(export_dealer_eval_pdf, row)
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


async def _manager_month(month: str, create: bool = True) -> Optional[dict]:
    doc = await db.manager_shifts.find_one({"month": month}, {"_id": 0})
    if doc or not create:
        return doc
    # New month: carry the manager roster over from the latest earlier month
    prev = await db.manager_shifts.find({"month": {"$lt": month}}, {"_id": 0, "managers": 1}).sort("month", -1).limit(1).to_list(1)
    doc = {
        "month": month,
        "managers": [{"id": uuid.uuid4().hex, "name": m["name"]} for m in (prev[0]["managers"] if prev else [])],
        "entries": {},
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        await db.manager_shifts.insert_one(doc.copy())
    except Exception:
        pass  # created concurrently by another PC
    return await db.manager_shifts.find_one({"month": month}, {"_id": 0})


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
    await db.manager_shifts.update_one({"month": month}, {"$push": {"managers": {"id": uuid.uuid4().hex, "name": name}}})
    await audit("managershift", month, "create", current, f"{month} · {name} eklendi")
    return await _manager_month(month)


@api.put("/manager-shifts/{month}/order")
async def reorder_shift_managers(month: str, body: ManagerOrder, current=Depends(get_current_user)):
    _check_month(month)
    doc = await _manager_month(month)
    by_id = {m["id"]: m for m in doc.get("managers") or []}
    ordered = [by_id[i] for i in body.ids if i in by_id] + [m for m in doc.get("managers") or [] if m["id"] not in body.ids]
    await db.manager_shifts.update_one({"month": month}, {"$set": {"managers": ordered}})
    return await _manager_month(month)


@api.delete("/manager-shifts/{month}/managers/{mid}")
async def remove_shift_manager(month: str, mid: str, current=Depends(get_current_user)):
    require_admin(current)
    _check_month(month)
    doc = await _manager_month(month, create=False)
    m = next((x for x in (doc or {}).get("managers") or [] if x["id"] == mid), None)
    if not m:
        raise HTTPException(status_code=404, detail="Bulunamadı")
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
        await db.manager_shifts.update_one({"month": month}, {"$unset": {key: ""}})
    else:
        await db.manager_shifts.update_one({"month": month}, {"$set": {key: {
            "in": body.time_in, "out": body.time_out, "by": current.get("username", ""),
            "at": datetime.now(timezone.utc).isoformat(),
        }}})
    return {"ok": True}


@api.get("/manager-shifts/{month}/pdf")
async def manager_shifts_pdf(month: str, current=Depends(get_current_user)):
    _check_month(month)
    doc = await _manager_month(month)
    data = await asyncio.to_thread(export_manager_shifts_pdf, doc)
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


@api.get("/logs")
async def list_logs(
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    shift: Optional[str] = None,
    author: Optional[str] = None,
    category: Optional[str] = None,
    q: Optional[str] = None,
    current=Depends(get_current_user),
):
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
        flt["$or"] = [
            {"message": {"$regex": re.escape(q), "$options": "i"}},
            {"location": {"$regex": re.escape(q), "$options": "i"}},
        ]
    rows = await db.logs.find(flt, {"_id": 0}).sort("created_at", -1).to_list(2000)
    return rows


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
    current=Depends(get_current_user),
):
    if current.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin only")
    flt: dict = {}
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
    return await db.audit_logs.find(flt, {"_id": 0}).sort("at", -1).to_list(1000)




# ---------------- File Upload / Download Routes ----------------
MAX_UPLOAD_BYTES = 15 * 1024 * 1024


@api.post("/uploads")
async def upload_file(file: UploadFile = File(...), current=Depends(get_current_user)):
    ext = (file.filename or "").rsplit(".", 1)[-1].lower() if "." in (file.filename or "") else "bin"
    if ext not in MIME_TYPES:
        raise HTTPException(status_code=400, detail="Yalnızca resim dosyaları yüklenebilir (jpg, png, webp, gif, heic).")
    content_type = MIME_TYPES.get(ext, file.content_type or "application/octet-stream")
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="Boş dosya")
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Dosya çok büyük (en fazla 15 MB).")

    file_id = str(uuid.uuid4())
    path = f"{APP_NAME}/uploads/{current.get('id', 'anon')}/{file_id}.{ext}"
    try:
        result = put_object(path, data, content_type)
    except Exception as e:
        logger.error(f"Storage upload failed: {e}")
        raise HTTPException(status_code=502, detail="Dosya yüklenemedi")

    doc = {
        "id": file_id,
        "storage_path": result["path"],
        "original_filename": file.filename or f"{file_id}.{ext}",
        "content_type": content_type,
        "size": result.get("size", len(data)),
        "is_deleted": False,
        "uploaded_by": current.get("username", ""),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.files.insert_one(doc.copy())
    return {
        "id": file_id,
        "filename": doc["original_filename"],
        "content_type": content_type,
        "size": doc["size"],
    }


async def _resolve_file_for_auth(file_id: str, authorization: Optional[str], auth_q: Optional[str]) -> dict:
    """Reusable auth resolution that supports both header and ?auth= query token."""
    token = None
    if authorization and authorization.startswith("Bearer "):
        token = authorization[7:]
    elif auth_q:
        token = auth_q
    if not token:
        raise HTTPException(status_code=401, detail="Yetkisiz")
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALG])
        if payload.get("type") != "access":
            raise HTTPException(status_code=401, detail="Geçersiz token tipi")
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token süresi doldu")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Geçersiz token")
    user = await db.users.find_one({"id": payload.get("sub")}, {"_id": 0, "id": 1, "pw_changed_at": 1})
    if not user:
        raise HTTPException(status_code=401, detail="Kullanıcı bulunamadı")
    if user.get("pw_changed_at", 0) > payload.get("iat", 0):
        raise HTTPException(status_code=401, detail="Şifre değişti, tekrar giriş yapın")

    record = await db.files.find_one({"id": file_id, "is_deleted": False}, {"_id": 0})
    if not record:
        raise HTTPException(status_code=404, detail="Dosya bulunamadı")
    return record


@api.get("/uploads/{file_id}")
async def download_file(
    file_id: str,
    authorization: Optional[str] = Header(None),
    auth: Optional[str] = Query(None),
):
    record = await _resolve_file_for_auth(file_id, authorization, auth)
    try:
        data, content_type = get_object(record["storage_path"])
    except Exception as e:
        logger.error(f"Storage download failed: {e}")
        raise HTTPException(status_code=502, detail="Dosya alınamadı")
    return Response(
        content=data,
        media_type=record.get("content_type") or content_type,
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
    to: List[EmailStr]
    subject: str
    body: str  # plain text body (will be rendered as HTML)
    kind: Optional[str] = None  # "incident" | "cashcount" | "tipcount"
    record_id: Optional[str] = None  # if provided + kind, attach Excel
    cc: Optional[List[EmailStr]] = None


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
    return {
        "enabled": bool(RESEND_API_KEY),
        "sender": SENDER_EMAIL,
    }


@api.post("/email/send")
async def send_email(body: EmailSendRequest, current=Depends(get_current_user)):
    if not RESEND_API_KEY:
        raise HTTPException(
            status_code=503,
            detail="Mail servisi yapılandırılmamış. Yöneticiniz RESEND_API_KEY tanımlamalı.",
        )

    attachments = []
    kind_mod = {"incident": "incidents", "cashcount": "cashcount", "tipcount": "tipcount", "blacklist": "blacklist", "log": "cctvlog"}
    if body.kind and kind_mod.get(body.kind) and not user_allowed(current, kind_mod[body.kind]):
        raise HTTPException(status_code=403, detail="Bu modüle erişim yetkiniz yok")
    if body.kind and body.record_id:
        if body.kind == "incident":
            doc = await db.incidents.find_one({"id": body.record_id}, {"_id": 0})
            if doc:
                imgs = await _load_incident_images(doc.get("images") or [])
                data = await asyncio.to_thread(export_incident_pdf, doc, [(n, b) for (n, b, _ct) in imgs])
                attachments.append({
                    "filename": f"incident_{doc.get('report_no', '')}.pdf",
                    "content": list(data),
                })
        elif body.kind == "cashcount":
            doc = await db.cash_counts.find_one({"id": body.record_id}, {"_id": 0})
            if doc:
                data = await asyncio.to_thread(export_cash_pdf, doc)
                attachments.append({
                    "filename": f"cash_count_{doc.get('date', '')}.pdf",
                    "content": list(data),
                })
        elif body.kind == "tipcount":
            doc = await db.tip_counts.find_one({"id": body.record_id}, {"_id": 0})
            if doc:
                data = await asyncio.to_thread(export_tip_pdf, doc)
                attachments.append({
                    "filename": f"tip_count_{doc.get('date', '')}.pdf",
                    "content": list(data),
                })
        elif body.kind == "blacklist":
            doc = await db.blacklist.find_one({"id": body.record_id}, {"_id": 0})
            if doc:
                imgs = await _load_incident_images(doc.get("images") or [])
                data = await asyncio.to_thread(export_blacklist_pdf, doc, [(n, b) for (n, b, _ct) in imgs])
                attachments.append({
                    "filename": f"blacklist_{doc.get('details_no', '')}.pdf",
                    "content": list(data),
                })
        elif body.kind == "log":
            doc = await db.logs.find_one({"id": body.record_id}, {"_id": 0})
            if doc:
                imgs = await _load_incident_images(doc.get("images") or [])
                data = await asyncio.to_thread(export_log_pdf, doc, [(n, b) for (n, b, _ct) in imgs])
                attachments.append({
                    "filename": f"cctv_log_{doc.get('date', '')}.pdf",
                    "content": list(data),
                })

    params = {
        "from": SENDER_EMAIL,
        "to": list(body.to),
        "subject": body.subject,
        "html": _text_to_html(body.body),
    }
    if body.cc:
        params["cc"] = list(body.cc)
    if attachments:
        params["attachments"] = attachments

    try:
        result = await asyncio.to_thread(resend.Emails.send, params)
        # Log to DB for audit
        await db.email_logs.insert_one({
            "id": str(uuid.uuid4()),
            "to": list(body.to),
            "subject": body.subject,
            "kind": body.kind,
            "record_id": body.record_id,
            "sent_by": current.get("username", ""),
            "result_id": result.get("id") if isinstance(result, dict) else None,
            "sent_at": datetime.now(timezone.utc).isoformat(),
        })
        return {"ok": True, "id": result.get("id") if isinstance(result, dict) else None}
    except Exception as e:
        logger.error(f"Mail gönderim hatası: {e}")
        raise HTTPException(status_code=500, detail=f"Mail gönderilemedi: {e}")




# ---------------- Health ----------------
@api.get("/")
async def root():
    return {"status": "ok", "service": "casino-ops"}


# ---------------- Startup ----------------
async def seed_admin():
    admin_username = os.environ.get("ADMIN_USERNAME", "admin").lower()
    admin_password = os.environ.get("ADMIN_PASSWORD", "admin123")
    existing = await db.users.find_one({"username": admin_username})
    if existing is None:
        await db.users.insert_one({
            "id": str(uuid.uuid4()),
            "username": admin_username,
            "name": "Admin",
            "role": "admin",
            "password_hash": hash_password(admin_password),
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        logger.info(f"Admin seeded: {admin_username}")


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
    await db.dealer_evals.create_index("id")
    await db.dealer_evals.create_index("date")
    await db.manager_shifts.create_index("month", unique=True)
    await db.login_attempts.create_index("identifier")
    await seed_admin()
    if RESEND_API_KEY:
        logger.info(f"Email sending enabled (Resend, sender: {SENDER_EMAIL})")
    else:
        logger.warning("Email sending disabled: RESEND_API_KEY is not set in backend/.env")
    await _migrate_monthly_incidents()
    await _migrate_global_blacklist()
    STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    logger.info(f"File storage: {STORAGE_DIR}")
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
    data = await asyncio.to_thread(export_incident_stats_pdf, stats)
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
backup_router, backup_scheduler = backup.build_router(db, get_current_user, put_object, get_object, APP_NAME)
app.include_router(backup_router)

CORS_ORIGINS = [o.strip() for o in os.environ.get("CORS_ORIGINS", "*").split(",") if o.strip()] or ["*"]
# Browsers reject a literal "*" for credentialed requests, so "*" means:
# echo back whatever origin is calling (any PC on the network).
_cors_any = "*" in CORS_ORIGINS

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=[] if _cors_any else CORS_ORIGINS,
    allow_origin_regex=".*" if _cors_any else None,
    allow_methods=["*"],
    allow_headers=["*"],
)
