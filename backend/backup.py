"""Scheduled + manual database backups (gzip JSON in file storage), with restore."""
import asyncio
import gzip
import logging
import uuid
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo

from bson import json_util
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel

logger = logging.getLogger(__name__)

SKIP_COLLECTIONS = {"backups", "login_attempts", "settings", "cron_runs"}
CHECK_INTERVAL_SEC = 15 * 60


class BackupScheduler:
    """Checks every 15 minutes whether the daily/weekly/monthly backup is due."""

    def __init__(self, job):
        self._job = job
        self._task = None

    def start(self):
        if self._task is None:
            self._task = asyncio.create_task(self._loop())

    async def stop(self):
        if self._task:
            self._task.cancel()
            self._task = None

    async def _loop(self):
        while True:
            try:
                await self._job()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logger.error(f"Backup check failed: {e}")
            await asyncio.sleep(CHECK_INTERVAL_SEC)
DEFAULT_SETTINGS = {"time": "07:00", "timezone": "Europe/Nicosia", "offset_hours": 0}


class BackupSettings(BaseModel):
    time: str
    timezone: str
    offset_hours: int = 0


def build_router(db, get_current_user, put_object, get_object, app_name: str) -> APIRouter:
    router = APIRouter(prefix="/api")
    running = asyncio.Lock()

    def _admin(current: dict):
        if current.get("role") != "admin":
            raise HTTPException(status_code=403, detail="Admin only")

    async def _settings() -> dict:
        doc = await db.settings.find_one({"_id": "backup"}) or {}
        return {**DEFAULT_SETTINGS, **{k: v for k, v in doc.items() if k != "_id"}}

    def _local_now(s: dict) -> datetime:
        return datetime.now(ZoneInfo(s["timezone"])) + timedelta(hours=int(s.get("offset_hours") or 0))

    async def create_backup(kinds: list, by: str) -> dict:
        async with running:
            names = [n for n in await db.list_collection_names() if n not in SKIP_COLLECTIONS and not n.startswith("system.")]
            dump = {}
            counts = {}
            for n in names:
                rows = await db[n].find({}).to_list(None)
                dump[n] = rows
                counts[n] = len(rows)
            raw = gzip.compress(json_util.dumps(dump).encode())
            bid = str(uuid.uuid4())
            path = f"{app_name}/backups/{bid}.json.gz"
            await asyncio.to_thread(put_object, path, raw, "application/gzip")
            rec = {
                "id": bid, "kinds": kinds, "storage_path": path, "size": len(raw), "counts": counts,
                "created_by": by, "created_at": datetime.now(timezone.utc).isoformat(),
            }
            await db.backups.insert_one(rec.copy())
            logger.info(f"Backup {bid} {kinds} {len(raw)} bytes")
            return rec

    async def run_scheduled():
        s = await _settings()
        now = _local_now(s)
        if now.strftime("%H:%M") < s["time"]:
            return
        day = now.strftime("%Y-%m-%d")
        if s.get("last_daily") == day:
            return
        kinds = ["daily"]
        if now.weekday() == 0:
            kinds.append("weekly")
        if now.day == 1:
            kinds.append("monthly")
        await db.settings.update_one({"_id": "backup"}, {"$set": {"last_daily": day}}, upsert=True)
        try:
            await create_backup(kinds, "system")
        except Exception as e:
            logger.error(f"Scheduled backup failed: {e}")
            await db.settings.update_one({"_id": "backup"}, {"$unset": {"last_daily": ""}})

    @router.get("/backups/settings")
    async def get_settings(current=Depends(get_current_user)):
        _admin(current)
        s = await _settings()
        return {**s, "local_now": _local_now(s).strftime("%Y-%m-%d %H:%M")}

    @router.put("/backups/settings")
    async def put_settings(body: BackupSettings, current=Depends(get_current_user)):
        _admin(current)
        try:
            ZoneInfo(body.timezone)
            datetime.strptime(body.time, "%H:%M")
        except Exception:
            raise HTTPException(status_code=400, detail="Geçersiz saat veya saat dilimi")
        if not -2 <= body.offset_hours <= 2:
            raise HTTPException(status_code=400, detail="Düzeltme -2 ile +2 saat arasında olmalı")
        await db.settings.update_one({"_id": "backup"}, {"$set": body.model_dump()}, upsert=True)
        return await get_settings(current)

    @router.get("/backups")
    async def list_backups(current=Depends(get_current_user)):
        _admin(current)
        return await db.backups.find({}, {"_id": 0}).sort("created_at", -1).to_list(5000)

    @router.post("/backups")
    async def manual_backup(current=Depends(get_current_user)):
        _admin(current)
        return await create_backup(["manual"], current.get("username", ""))

    @router.get("/backups/{bid}/download")
    async def download_backup(bid: str, current=Depends(get_current_user)):
        _admin(current)
        rec = await db.backups.find_one({"id": bid}, {"_id": 0})
        if not rec:
            raise HTTPException(status_code=404, detail="Yedek bulunamadı")
        data, _ = await asyncio.to_thread(get_object, rec["storage_path"])
        name = f"yedek_{rec['created_at'][:16].replace(':', '-')}.json.gz"
        return Response(content=data, media_type="application/gzip",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @router.post("/backups/{bid}/restore")
    async def restore_backup(bid: str, current=Depends(get_current_user)):
        _admin(current)
        rec = await db.backups.find_one({"id": bid}, {"_id": 0})
        if not rec:
            raise HTTPException(status_code=404, detail="Yedek bulunamadı")
        data, _ = await asyncio.to_thread(get_object, rec["storage_path"])
        dump = json_util.loads(gzip.decompress(data).decode())
        safety = await create_backup(["pre-restore"], current.get("username", ""))
        try:
            async with running:
                for name, rows in dump.items():
                    if name in SKIP_COLLECTIONS:
                        continue
                    await db[name].delete_many({})
                    if rows:
                        await db[name].insert_many(rows)
        except Exception as e:
            logger.error(f"Restore failed: {e}")
            raise HTTPException(status_code=500, detail="Geri yükleme yarıda kaldı. 'Geri yükleme öncesi' yedeğini geri yükleyerek eski haline dönebilirsiniz.")
        return {"ok": True, "restored": rec["id"], "safety_backup": safety["id"]}

    return router, BackupScheduler(run_scheduled)
