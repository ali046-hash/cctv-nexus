"""License verification.

A license is a JWT signed with Ed25519 (EdDSA). Licenses are issued offline with
tools/license_issuer.py, which holds the private key; the server only knows the
public key, so a copy of the code cannot mint its own licenses.

Claims:
    iss       "cctv-nexus"            product the license belongs to
    sub       customer name
    lid       license id
    iat/exp   issue / expiry time (exp optional = perpetual)
    features  list of module names, or ["*"] for everything
    max_users optional user limit

Nothing is blocked unless LICENSE_ENFORCE=true. Until then the status is only
reported, which lets licensing be rolled out without touching existing installs.
"""
import logging
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

import jwt
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

logger = logging.getLogger(__name__)

PRODUCT = "cctv-nexus"
SETTINGS_ID = "license"


@dataclass
class LicenseState:
    status: str = "unlicensed"  # unlicensed | valid | expired | invalid
    enforced: bool = False
    customer: str = ""
    license_id: str = ""
    features: List[str] = field(default_factory=list)
    max_users: Optional[int] = None
    issued_at: Optional[str] = None
    expires_at: Optional[str] = None
    message: str = ""

    @property
    def valid(self) -> bool:
        return self.status == "valid"


def _read_public_key(value: str) -> Optional[str]:
    """Accepts the PEM text itself or a path to a .pem file."""
    value = (value or "").strip()
    if not value:
        return None
    if "BEGIN PUBLIC KEY" in value:
        return value.replace("\\n", "\n")
    path = Path(value)
    if not path.is_absolute():
        path = Path(__file__).resolve().parent / path
    return path.read_text() if path.is_file() else None


def _iso(ts) -> Optional[str]:
    return datetime.fromtimestamp(int(ts), timezone.utc).isoformat() if ts else None


class LicenseManager:
    def __init__(self, db, public_key: Optional[str], enforce: bool):
        self.db = db
        self.public_key = public_key
        self.enforce = enforce
        self.state = LicenseState(enforced=enforce, message="Lisans yüklenmedi")

    @classmethod
    def from_env(cls, db) -> "LicenseManager":
        key = _read_public_key(os.environ.get("LICENSE_PUBLIC_KEY", ""))
        enforce = os.environ.get("LICENSE_ENFORCE", "false").strip().lower() in ("1", "true", "yes")
        if enforce and not key:
            logger.error("LICENSE_ENFORCE is on but LICENSE_PUBLIC_KEY is missing; licensing stays off")
            enforce = False
        return cls(db, key, enforce)

    def verify(self, token: str) -> LicenseState:
        st = LicenseState(enforced=self.enforce)
        token = (token or "").strip()
        if not token:
            st.message = "Lisans yüklenmedi"
            return st
        if not self.public_key:
            st.status, st.message = "invalid", "Sunucuda lisans doğrulama anahtarı tanımlı değil"
            return st
        try:
            claims = jwt.decode(
                token, self.public_key, algorithms=["EdDSA"], issuer=PRODUCT,
                options={"require": ["iss", "sub", "iat"], "verify_exp": False},
            )
        except jwt.InvalidTokenError as e:
            st.status, st.message = "invalid", f"Lisans doğrulanamadı: {e}"
            return st
        st.customer = str(claims.get("sub", ""))
        st.license_id = str(claims.get("lid", ""))
        st.features = [str(f) for f in claims.get("features") or ["*"]]
        st.max_users = claims.get("max_users")
        st.issued_at = _iso(claims.get("iat"))
        st.expires_at = _iso(claims.get("exp"))
        exp = claims.get("exp")
        if exp and int(exp) < datetime.now(timezone.utc).timestamp():
            st.status, st.message = "expired", "Lisans süresi doldu"
        else:
            st.status, st.message = "valid", "Lisans geçerli"
        return st

    async def load(self):
        doc = await self.db.settings.find_one({"_id": SETTINGS_ID}) or {}
        token = doc.get("token") or os.environ.get("LICENSE_KEY", "")
        self.state = self.verify(token)
        logger.info(f"License: {self.state.status} ({self.state.customer or '-'}), enforced={self.enforce}")

    async def install(self, token: str) -> LicenseState:
        st = self.verify(token)
        if not st.valid:
            raise HTTPException(status_code=400, detail=st.message)
        await self.db.settings.update_one({"_id": SETTINGS_ID}, {"$set": {"token": token.strip()}}, upsert=True)
        self.state = st
        return st

    # ---- checks used by the rest of the app ----
    def has_feature(self, name: str) -> bool:
        if not self.enforce:
            return True
        return self.state.valid and ("*" in self.state.features or name in self.state.features)

    def require_feature(self, name: str):
        """FastAPI dependency: Depends(license_manager.require_feature("dealer"))."""
        async def _dep():
            if not self.has_feature(name):
                raise HTTPException(status_code=402, detail="Bu özellik lisansınızda yok")
        return _dep

    async def check_user_limit(self):
        if not self.enforce or not self.state.valid or not self.state.max_users:
            return
        if await self.db.users.count_documents({}) >= int(self.state.max_users):
            raise HTTPException(status_code=402, detail=f"Lisans en fazla {self.state.max_users} kullanıcıya izin veriyor")

    def public_status(self) -> dict:
        return asdict(self.state)


class LicenseInstall(BaseModel):
    token: str


def build_router(manager: LicenseManager, get_current_user) -> APIRouter:
    router = APIRouter(prefix="/api")

    def _admin(current: dict):
        if current.get("role") != "admin":
            raise HTTPException(status_code=403, detail="Yetkisiz")

    @router.get("/license")
    async def license_status(current=Depends(get_current_user)):
        _admin(current)
        return manager.public_status()

    @router.put("/license")
    async def license_install(body: LicenseInstall, current=Depends(get_current_user)):
        _admin(current)
        await manager.install(body.token)
        return manager.public_status()

    return router
