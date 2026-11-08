"""Live collaborative editing for Cash Count records over WebSocket."""
import asyncio
import json
import logging
import uuid
from typing import Callable, Dict, Set

import jwt
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

logger = logging.getLogger(__name__)

ROOT_FIELDS = {"date", "rates", "slot_drop", "slot_result", "cash_game_result", "notes", "games"}
TABLE_FIELDS = {
    "float_qty", "plaque", "close", "close_time", "cash_usd", "cash_eur", "cash_try", "cash_gbp",
    "cash_usd_total", "cash_eur_total", "cash_try_total", "cash_gbp_total", "slips", "fill", "credit",
}


def _split_key(key: str):
    code, _, no = key.rpartition("-")
    return code, int(no)


def apply_ops(doc: dict, ops: list, can_edit_float: bool) -> dict:
    """Apply ops to doc in-place; return the Mongo $set payload."""
    tables = doc.setdefault("tables", [])
    sets: dict = {}
    for op in ops:
        key, field, sub, value = op.get("key"), op.get("field"), op.get("sub"), op.get("value")
        if not key:
            if field in ROOT_FIELDS:
                doc[field] = value
                sets[field] = value
            continue
        if field not in TABLE_FIELDS or (field == "float_qty" and not can_edit_float):
            continue
        try:
            code, no = _split_key(str(key))
        except ValueError:
            continue
        idx = next((i for i, t in enumerate(tables) if t.get("game_code") == code and t.get("table_no") == no), None)
        if idx is None:
            tables.append({"game_code": code, "table_no": no})
            idx = len(tables) - 1
            sets[f"tables.{idx}"] = tables[idx]
        t = tables[idx]
        if sub is not None:
            m = dict(t.get(field) or {})
            if value is None:
                m.pop(str(sub), None)
            else:
                m[str(sub)] = value
            t[field] = m
        else:
            t[field] = value
        if f"tables.{idx}" not in sets:
            sets[f"tables.{idx}.{field}"] = t[field]
    return sets


def build_router(db, jwt_secret: str, jwt_alg: str, user_allowed: Callable[[dict, str], bool]) -> APIRouter:
    router = APIRouter()
    rooms: Dict[str, Set[WebSocket]] = {}
    locks: Dict[str, asyncio.Lock] = {}
    focus: Dict[str, dict] = {}

    async def _auth(token: str):
        try:
            payload = jwt.decode(token or "", jwt_secret, algorithms=[jwt_alg])
        except jwt.InvalidTokenError:
            return None
        if payload.get("type") != "access":
            return None
        user = await db.users.find_one({"id": payload["sub"]}, {"_id": 0, "password_hash": 0})
        if not user or not user_allowed(user, "cashcount"):
            return None
        return user

    async def _broadcast(rid: str, msg: dict, skip: WebSocket):
        data = json.dumps(msg)
        dead = []
        for ws in list(rooms.get(rid, ())):
            if ws is skip:
                continue
            try:
                await ws.send_text(data)
            except Exception:
                dead.append(ws)
        for ws in dead:
            rooms.get(rid, set()).discard(ws)

    @router.websocket("/api/ws/cashcount/{rid}")
    async def cash_ws(ws: WebSocket, rid: str, auth: str = ""):
        user = await _auth(auth)
        if not user:
            await ws.close(code=4401)
            return
        doc = await db.cash_counts.find_one({"id": rid}, {"_id": 0})
        if not doc:
            await ws.close(code=4404)
            return
        await ws.accept()
        room = rooms.setdefault(rid, set())
        room.add(ws)
        cid = uuid.uuid4().hex[:8]
        uname = user.get("username", "")
        focus.setdefault(rid, {})
        lock = locks.setdefault(rid, asyncio.Lock())
        await ws.send_text(json.dumps({"type": "snapshot", "doc": doc, "focus": focus[rid]}))
        await _broadcast(rid, {"type": "presence", "count": len(room)}, None)
        is_admin = user.get("role") == "admin"
        try:
            while True:
                msg = json.loads(await ws.receive_text())
                if msg.get("type") == "focus":
                    key = msg.get("key") if isinstance(msg.get("key"), str) else None
                    focus[rid][cid] = {"by": uname, "key": key}
                    await _broadcast(rid, {"type": "focus", "cid": cid, "by": uname, "key": key}, ws)
                    continue
                if msg.get("type") != "ops" or not isinstance(msg.get("ops"), list):
                    continue
                async with lock:
                    cur = await db.cash_counts.find_one({"id": rid}, {"_id": 0})
                    if not cur:
                        continue
                    sets = apply_ops(cur, msg["ops"], is_admin)
                    if sets:
                        await db.cash_counts.update_one({"id": rid}, {"$set": sets})
                await _broadcast(rid, {"type": "ops", "ops": msg["ops"], "by": user.get("username", "")}, ws)
        except WebSocketDisconnect:
            pass
        except Exception as e:
            logger.warning(f"ws error: {e}")
        finally:
            room.discard(ws)
            focus.get(rid, {}).pop(cid, None)
            await _broadcast(rid, {"type": "focus", "cid": cid, "by": uname, "key": None}, None)
            await _broadcast(rid, {"type": "presence", "count": len(room)}, None)

    return router
