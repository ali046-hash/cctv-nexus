"""CCTV Log · "Kendime Not": personal notes. Every note belongs to the user who wrote it; nobody else
(administrators included) can list, open, change or delete it. A note that is not the requester's
own answers 404, so its existence is not revealed either. Separate from the CCTV Log entries.

    GET    /api/notes?q=&date_from=&date_to=&importance=&pinned=
    POST   /api/notes
    PUT    /api/notes/{id}
    PATCH  /api/notes/{id}      {"pinned": true|false}
    DELETE /api/notes/{id}
"""
import re
import uuid
from datetime import datetime, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field, field_validator

COLLECTION = "personal_notes"
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
Importance = Literal["low", "normal", "high", "critical"]


class NoteIn(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    body: str = Field("", max_length=20000)
    importance: Importance = "normal"
    pinned: bool = False
    note_date: str = ""
    note_time: str = ""

    @field_validator("title")
    @classmethod
    def _title(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Başlık boş olamaz")
        return v

    @field_validator("note_date")
    @classmethod
    def _date(cls, v: str) -> str:
        if v and not DATE_RE.match(v):
            raise ValueError("Tarih YYYY-AA-GG biçiminde olmalı")
        return v

    @field_validator("note_time")
    @classmethod
    def _time(cls, v: str) -> str:
        if v and not TIME_RE.match(v):
            raise ValueError("Saat SS:DD biçiminde olmalı")
        return v


class PinIn(BaseModel):
    pinned: bool


async def ensure_indexes(db):
    await db[COLLECTION].create_index("id", unique=True)
    await db[COLLECTION].create_index([("owner_id", 1), ("pinned", -1), ("note_date", -1), ("note_time", -1)])


def build_router(db, get_current_user, audit) -> APIRouter:
    router = APIRouter(prefix="/api/notes")
    col = db[COLLECTION]

    async def own(note_id: str, current: dict) -> dict:
        doc = await col.find_one({"id": note_id, "owner_id": current["id"]}, {"_id": 0})
        if not doc:
            raise HTTPException(status_code=404, detail="Not bulunamadı")
        return doc

    @router.get("")
    async def list_notes(response: Response, q: Optional[str] = Query(None, max_length=200),
                         date_from: Optional[str] = None, date_to: Optional[str] = None,
                         importance: Optional[Importance] = None, pinned: Optional[bool] = None,
                         skip: int = Query(0, ge=0), limit: int = Query(200, ge=1, le=1000),
                         current=Depends(get_current_user)):
        flt: dict = {"owner_id": current["id"]}
        for v in (date_from, date_to):
            if v and not DATE_RE.match(v):
                raise HTTPException(status_code=400, detail="Tarih YYYY-AA-GG biçiminde olmalı")
        if date_from or date_to:
            flt["note_date"] = {k: v for k, v in (("$gte", date_from), ("$lte", date_to)) if v}
        if importance:
            flt["importance"] = importance
        if pinned is not None:
            flt["pinned"] = pinned
        if q and q.strip():
            rx = {"$regex": re.escape(q.strip()), "$options": "i"}
            flt["$or"] = [{"title": rx}, {"body": rx}]
        response.headers["X-Total-Count"] = str(await col.count_documents(flt))
        return await col.find(flt, {"_id": 0, "owner_id": 0}).sort(
            [("pinned", -1), ("note_date", -1), ("note_time", -1), ("created_at", -1)]).skip(skip).limit(limit).to_list(limit)

    @router.post("")
    async def create_note(body: NoteIn, current=Depends(get_current_user)):
        now = datetime.now(timezone.utc)
        doc = {"id": str(uuid.uuid4()), "owner_id": current["id"], "owner_username": current.get("username", ""),
               **body.model_dump(), "created_at": now.isoformat(), "updated_at": now.isoformat()}
        if not doc["note_date"]:
            doc["note_date"] = datetime.now().strftime("%Y-%m-%d")
        await col.insert_one(dict(doc))
        # The audit trail records that a personal note changed, never its content
        await audit("note", doc["id"], "create", current, "Kişisel not")
        doc.pop("owner_id")
        return doc

    @router.put("/{note_id}")
    async def update_note(note_id: str, body: NoteIn, current=Depends(get_current_user)):
        await own(note_id, current)
        changes = {**body.model_dump(), "updated_at": datetime.now(timezone.utc).isoformat()}
        if not changes["note_date"]:
            changes.pop("note_date")
        await col.update_one({"id": note_id, "owner_id": current["id"]}, {"$set": changes})
        await audit("note", note_id, "update", current, "Kişisel not")
        doc = await own(note_id, current)
        doc.pop("owner_id", None)
        return doc

    @router.patch("/{note_id}")
    async def pin_note(note_id: str, body: PinIn, current=Depends(get_current_user)):
        await own(note_id, current)
        await col.update_one({"id": note_id, "owner_id": current["id"]},
                             {"$set": {"pinned": body.pinned, "updated_at": datetime.now(timezone.utc).isoformat()}})
        doc = await own(note_id, current)
        doc.pop("owner_id", None)
        return doc

    @router.delete("/{note_id}")
    async def delete_note(note_id: str, current=Depends(get_current_user)):
        await own(note_id, current)
        await col.delete_one({"id": note_id, "owner_id": current["id"]})
        await audit("note", note_id, "delete", current, "Kişisel not")
        return {"ok": True}

    return router
