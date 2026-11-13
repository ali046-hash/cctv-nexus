"""Database + photo backups with restore.

Every backup stores the database as gzip JSON. Photos are immutable once uploaded,
so they are not duplicated into every daily backup (the disk would fill up within
months). Instead:

* the downloadable package (.zip) contains the database AND every photo it refers to,
  so a single file is enough to move or rebuild an installation;
* importing such a package writes the photos back into storage;
* with BACKUP_MIRROR_DIR set (external disk / network share), each backup is copied
  there together with any photos the mirror does not have yet.

A backup is written to disk a few hundred records at a time, in a worker thread, so the
server keeps answering everyone else while it runs and memory use does not grow with the
size of the database. On a replica set all collections are read at one point in time.
"""
import asyncio
import gzip
import hashlib
import json
import logging
import os
import secrets
import shutil
import threading
import time
import uuid
import zipfile
from datetime import datetime, timezone, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from bson import json_util
from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from pymongo.errors import PyMongoError
from starlette.background import BackgroundTask

import name_policy

logger = logging.getLogger(__name__)

# Not part of an in-app backup and never restored: bookkeeping of this server. Login sessions in
# particular must not come back with a restore (an ended session would be valid again).
SKIP_COLLECTIONS = {"backups", "login_attempts", "settings", "cron_runs", "sessions"}
# A restore never replaces these: they are the record of what happened, not business data.
RESTORE_PRESERVE = {"audit_logs", "email_logs"}
# Every collection the application uses. With MongoDB authentication on, the application's own
# database user may write only these (tools/mongo_auth_setup.py), and may only ADD entries to the
# append-only ones. A restore therefore skips collections that are not in this list (for example
# leftovers of another program in an imported backup) instead of failing half way.
APP_COLLECTIONS = frozenset({
    "users", "audit_logs", "login_attempts", "team_members", "custom_lookups", "incidents", "counters", "files",
    "cash_counts", "visitors", "tip_counts", "blacklist", "dealer_evals", "manager_shifts", "logs", "email_logs",
    "backups", "settings", "sessions", "personal_notes",
})
APPEND_ONLY = frozenset({"audit_logs", "email_logs"})
CHECK_INTERVAL_SEC = 15 * 60
MAX_IMPORT_BYTES = 300 * 1024 * 1024  # plain .json.gz database dumps
PACKAGE_DB_NAME = "database.json.gz"
PACKAGE_PHOTO_DIR = "photos/"
PKG_COOKIE = "cctv_pkg"
TICKET_SECONDS = 120
DUMP_BATCH = 500  # records per step while writing a backup

# One-time download tickets for the full package. Kept in memory only (single worker), never in a URL.
_PKG_TICKETS: dict = {}


def _issue_ticket(bid: str, user_id: str) -> str:
    now = time.time()
    for t in [t for t, v in _PKG_TICKETS.items() if v["exp"] < now]:
        _PKG_TICKETS.pop(t, None)
    ticket = secrets.token_urlsafe(32)
    _PKG_TICKETS[ticket] = {"bid": bid, "uid": user_id, "exp": now + TICKET_SECONDS}
    return ticket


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


def mirror_dir() -> Path | None:
    value = (os.environ.get("BACKUP_MIRROR_DIR") or "").strip()
    return Path(value) if value else None


# ---------------- file helpers (blocking, run in threads) ----------------

def file_paths(rows) -> list[str]:
    """Storage paths of photo records, without repeats, in their original order."""
    seen: dict = {}
    for row in rows or []:
        p = row.get("storage_path") if isinstance(row, dict) else None
        if p:
            seen.setdefault(p, None)
    return list(seen)


def photo_paths(dump: dict) -> list[str]:
    """Storage paths of every photo record in a database dump (deleted ones too,
    so restoring an older state never points at a missing file)."""
    return file_paths(dump.get("files"))


def _safe(storage_file, rel: str) -> Path | None:
    try:
        return storage_file(rel)
    except ValueError:
        return None


# Photos are checked folder by folder: one directory listing gives every file's size, where asking
# each file separately costs system calls per photo (measured: about 30 s for 55,000 photos on a
# local Windows disk, more on a network share). Unusual paths are still checked file by file.

def _plain_name(name: str) -> bool:
    return bool(name) and name not in (".", "..") and Path(name).name == name


def _listing(folder: Path | None) -> dict | None:
    """{file name: size} of one folder; {} if the folder does not exist; None if it cannot be read."""
    if folder is None:
        return None
    try:
        with os.scandir(folder) as entries:
            return {e.name: e.stat().st_size for e in entries if e.is_file()}
    except (FileNotFoundError, NotADirectoryError):
        return {}
    except OSError:
        return None


def _file_size(f: Path | None) -> int | None:
    try:
        return f.stat().st_size if f is not None and f.is_file() else None
    except OSError:
        return None


def _by_folder(paths) -> dict:
    groups: dict = {}
    for p in paths:
        folder, _, name = p.rpartition("/")
        groups.setdefault(folder, []).append((p, name))
    return groups


def photo_sizes(paths, storage_file) -> dict:
    """{storage path: size} of the photo files that exist."""
    found = {}
    for folder, items in _by_folder(paths).items():
        listing = _listing(_safe(storage_file, folder)) if folder else None
        for p, name in items:
            if listing is not None and _plain_name(name):
                size = listing.get(name)
            else:
                size = _file_size(_safe(storage_file, p))
            if size is not None:
                found[p] = size
    return found


def photo_stats(paths, storage_file) -> dict:
    paths = list(paths)
    sizes = photo_sizes(paths, storage_file)
    count = sum(1 for p in paths if p in sizes)
    return {"count": count, "bytes": sum(sizes[p] for p in paths if p in sizes), "missing": len(paths) - count}


def _copy_atomic(src: Path, dst: Path):
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".part")
    shutil.copyfile(src, tmp)
    os.replace(tmp, dst)


def write_mirror(root: Path, bid: str, db_file: Path, paths, storage_file) -> dict:
    """Copies the database dump and every photo the mirror is missing (or has with another size)."""
    _copy_atomic(db_file, root / "database" / f"{bid}.json.gz")
    photos_root = (root / "photos").resolve()
    copied = present = 0
    for folder, items in _by_folder(paths).items():
        src_dir = _safe(storage_file, folder) if folder else None
        dst_dir = (photos_root / folder).resolve() if folder else None
        listed = src_dir is not None and dst_dir is not None and photos_root in dst_dir.parents
        src_list = _listing(src_dir) if listed else None
        dst_list = _listing(dst_dir) if listed else None
        for p, name in items:
            if src_list is not None and dst_list is not None and _plain_name(name):
                size = src_list.get(name)
                if size is None:
                    continue  # not on this server
                if dst_list.get(name) == size:
                    present += 1
                    continue
                _copy_atomic(src_dir / name, dst_dir / name)
                copied += 1
                continue
            src = _safe(storage_file, p)
            if not src or not src.is_file():
                continue
            dst = (root / "photos" / p).resolve()
            if root.resolve() not in dst.parents:
                continue
            if dst.is_file() and dst.stat().st_size == src.stat().st_size:
                present += 1
                continue
            _copy_atomic(src, dst)
            copied += 1
    return {"ok": True, "dir": str(root), "photos_copied": copied, "photos_present": present,
            "at": datetime.now(timezone.utc).isoformat()}


def write_package(dest: Path, db_file: Path, storage_file) -> int:
    """Database + the photos it refers to, in one zip. Photos are already compressed,
    so they are stored as-is."""
    paths = photo_paths(load_dump(db_file.read_bytes()))
    added = 0
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as z:
        z.write(db_file, PACKAGE_DB_NAME)
        for p in paths:
            f = _safe(storage_file, p)
            if f and f.is_file():
                z.write(f, PACKAGE_PHOTO_DIR + p)
                added += 1
    return added


def load_dump(raw_db: bytes) -> dict:
    dump = json_util.loads(gzip.decompress(raw_db).decode())
    if not isinstance(dump, dict) or not all(isinstance(v, list) for v in dump.values()):
        raise ValueError("unexpected layout")
    return dump


def read_for_restore(db_file: Path) -> tuple[dict, dict]:
    """Reads a stored backup and applies the name policy to its lists."""
    return name_policy.sanitize_dump(load_dump(db_file.read_bytes()))


def check_backup_file(db_file: Path | None) -> dict:
    """Re-reads a stored backup: the SHA-256 of the file and the record counts inside it
    (counts is None when the file cannot be read)."""
    if db_file is None or not db_file.is_file():
        return {"missing": True, "sha256": None, "counts": None}
    sha = hashlib.sha256()
    with open(db_file, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            sha.update(chunk)
    try:
        counts = {k: len(v) for k, v in load_dump(db_file.read_bytes()).items()}
    except Exception:
        counts = None
    return {"missing": False, "sha256": sha.hexdigest(), "counts": counts}


class _CountingFile:
    """The file a backup is written to; counts and hashes every byte on the way."""

    def __init__(self, path: Path):
        self._f = open(path, "wb")
        self.sha256 = hashlib.sha256()
        self.size = 0

    def write(self, data) -> int:
        self.sha256.update(data)
        self.size += len(data)
        return self._f.write(data)

    def flush(self):
        self._f.flush()

    def close(self):
        if not self._f.closed:
            self._f.flush()
            os.fsync(self._f.fileno())
            self._f.close()


class DumpWriter:
    """Writes a database dump to a gzip file one batch of records at a time, so the whole
    database is never held in memory. The content is the layout load_dump reads,
    {"collection": [record, ...], ...}, the same as older backups. The file only gets its
    final name once it is complete. The methods block: call them from a worker thread."""

    def __init__(self, target: Path):
        target.parent.mkdir(parents=True, exist_ok=True)
        self.target = target
        self.tmp = target.with_name(target.name + ".part")
        self._lock = threading.Lock()
        self._out = _CountingFile(self.tmp)
        self._gz = gzip.GzipFile(fileobj=self._out, mode="wb", compresslevel=6, mtime=0)
        self._gz.write(b"{")
        self._collections = 0
        self._records = 0

    def begin(self, name: str):
        with self._lock:
            self._gz.write((("], " if self._collections else "") + json.dumps(name) + ": [").encode())
            self._collections += 1
            self._records = 0

    def add(self, docs: list):
        if not docs:
            return
        text = json_util.dumps(docs)[1:-1]  # the records without the surrounding [ ]
        with self._lock:
            self._gz.write(((", " if self._records else "") + text).encode())
            self._records += len(docs)

    def finish(self) -> tuple[int, str]:
        with self._lock:
            self._gz.write(b"]}" if self._collections else b"}")
            self._gz.close()
            self._out.close()
            os.replace(self.tmp, self.target)
            return self._out.size, self._out.sha256.hexdigest()

    def abort(self):
        with self._lock:
            for close in (self._gz.close, self._out.close):
                try:
                    close()
                except Exception:
                    pass
            self.tmp.unlink(missing_ok=True)


def read_package(fobj, storage_file) -> tuple[bytes, dict, dict]:
    """Reads a backup package; writes photos that storage does not have yet.
    Only photos referenced by the package's own database are extracted."""
    with zipfile.ZipFile(fobj) as z:
        raw_db = z.read(PACKAGE_DB_NAME)
        dump = load_dump(raw_db)
        wanted = set(photo_paths(dump))
        written = existing = skipped = 0
        for info in z.infolist():
            if info.is_dir() or not info.filename.startswith(PACKAGE_PHOTO_DIR):
                continue
            rel = info.filename[len(PACKAGE_PHOTO_DIR):]
            target = _safe(storage_file, rel) if rel in wanted else None
            if target is None:
                skipped += 1
                continue
            if target.is_file():
                existing += 1
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(target.name + ".part")
            with z.open(info) as src, open(tmp, "wb") as dst:
                shutil.copyfileobj(src, dst, 1024 * 1024)
            os.replace(tmp, target)
            written += 1
    return raw_db, dump, {"written": written, "existing": existing, "skipped": skipped}


CAPACITY_LEVELS = ((90, "critical"), (80, "warn"), (70, "info"))
_LEVEL_ORDER = {"ok": 0, "info": 1, "warn": 2, "critical": 3}


def capacity_level(used_pct: float) -> str:
    for limit, name in CAPACITY_LEVELS:
        if used_pct >= limit:
            return name
    return "ok"


def disk_report(name: str, path: Path) -> dict:
    usage = shutil.disk_usage(path)
    pct = round(usage.used * 100 / usage.total, 1) if usage.total else 0.0
    return {"name": name, "path": str(path), "total_gb": round(usage.total / 1024**3, 1),
            "free_gb": round(usage.free / 1024**3, 1), "used_pct": pct, "level": capacity_level(pct)}


def build_router(db, get_current_user, put_object, get_object, storage_file, app_name: str, audit_fn,
                 secure_cookie: bool = False, storage_dir: Path | None = None):
    """audit_fn(entity, entity_id, action, current, label) writes to the audit trail."""
    router = APIRouter(prefix="/api")
    running = asyncio.Lock()

    def _admin(current: dict):
        if current.get("role") != "admin":
            raise HTTPException(status_code=403, detail="Admin only")

    @router.get("/system/capacity")
    async def capacity(current=Depends(get_current_user)):
        """Disk usage of the photo/backup storage and of the mirror folder, with warning levels
        (info 70 %, warn 80 %, critical 90 %). Admin only."""
        _admin(current)
        disks = []
        if storage_dir is not None:
            disks.append(await asyncio.to_thread(disk_report, "Sunucu diski (fotoğraf ve yedekler)", storage_dir))
        root = mirror_dir()
        if root and root.exists():
            disks.append(await asyncio.to_thread(disk_report, "Yedek kopya klasörü", root))
        overall = max((d["level"] for d in disks), key=lambda x: _LEVEL_ORDER[x], default="ok")
        return {"overall": overall, "disks": disks}

    @router.get("/backups/{bid}/verify")
    async def verify_backup(bid: str, current=Depends(get_current_user)):
        """Re-reads a stored backup and checks its SHA-256, that it can be read, and its record counts."""
        _admin(current)
        rec = await _record(bid)
        found = await asyncio.to_thread(check_backup_file, _safe(storage_file, rec["storage_path"]))
        digest = found["sha256"]
        readable = found["counts"] is not None
        counts_match = readable and found["counts"] == rec.get("counts")
        recorded = rec.get("sha256")
        checksum_ok = (recorded == digest) if recorded else None  # None: made before checksums were recorded
        ok = readable and counts_match and checksum_ok is not False
        recorded_now = False
        if not recorded and readable and counts_match:
            # A backup made before checksums existed: its checksum is recorded now, from the verified file
            await db.backups.update_one({"id": bid}, {"$set": {"sha256": digest}})
            recorded_now = True
        await audit_fn("backup", bid, "verify", current,
                       "bütünlük kontrolü " + ("tamam" if ok else "BAŞARISIZ" + (" (dosya yok)" if found["missing"] else "")))
        return {"id": bid, "ok": ok, "missing": found["missing"], "readable": readable, "counts_match": counts_match,
                "checksum_ok": checksum_ok, "sha256": digest, "sha256_recorded_now": recorded_now}

    async def _settings() -> dict:
        doc = await db.settings.find_one({"_id": "backup"}) or {}
        return {**DEFAULT_SETTINGS, **{k: v for k, v in doc.items() if k != "_id"}}

    def _local_now(s: dict) -> datetime:
        return datetime.now(ZoneInfo(s["timezone"])) + timedelta(hours=int(s.get("offset_hours") or 0))

    async def _mirror(bid: str, db_file: Path, paths) -> dict | None:
        root = mirror_dir()
        if not root:
            return None
        try:
            return await asyncio.to_thread(write_mirror, root, bid, db_file, paths, storage_file)
        except Exception as e:  # the backup itself is already safe on the local disk
            logger.error(f"Backup mirror to {root} failed: {e}")
            return {"ok": False, "dir": str(root), "error": str(e), "at": datetime.now(timezone.utc).isoformat()}

    def _db_path(bid: str) -> str:
        return f"{app_name}/backups/{bid}.json.gz"

    async def _register(bid: str, written: dict, kinds: list, by: str, **extra) -> dict:
        """Records a backup file that is already on disk. written: size, sha256, counts, photo_paths."""
        path = _db_path(bid)
        paths = written["photo_paths"]
        rec = {
            "id": bid, "kinds": kinds, "storage_path": path, "size": written["size"],
            "sha256": written["sha256"], "counts": written["counts"],
            "photos": await asyncio.to_thread(photo_stats, paths, storage_file),
            "created_by": by, "created_at": datetime.now(timezone.utc).isoformat(), **extra,
        }
        mirror = await _mirror(bid, storage_file(path), paths)
        if mirror:
            rec["mirror"] = mirror
        await db.backups.insert_one(rec.copy())
        return rec

    async def _dump_database(target: Path, session=None) -> dict:
        """Streams every business collection into a gzip file, DUMP_BATCH records at a time.
        Reading happens here; turning records into text, compressing and writing happen in a
        worker thread, so other requests are served in between."""
        names = [n for n in await db.list_collection_names() if n not in SKIP_COLLECTIONS and not n.startswith("system.")]
        writer = await asyncio.to_thread(DumpWriter, target)
        counts: dict = {}
        files: list = []
        try:
            for name in names:
                await asyncio.to_thread(writer.begin, name)
                counts[name] = 0
                cursor = db[name].find({}, batch_size=DUMP_BATCH, session=session)
                while batch := await cursor.to_list(length=DUMP_BATCH):
                    await asyncio.to_thread(writer.add, batch)
                    counts[name] += len(batch)
                    if name == "files":
                        files.extend({"storage_path": r.get("storage_path")} for r in batch)
            size, digest = await asyncio.to_thread(writer.finish)
        except BaseException:
            writer.abort()
            raise
        return {"size": size, "sha256": digest, "counts": counts, "photo_paths": file_paths(files)}

    async def _dump_consistent(target: Path) -> dict:
        """All collections from one point in time (snapshot read) when the database is a
        replica set; otherwise, or if that fails, collection by collection."""
        session = None
        client = getattr(db, "client", None)
        try:
            session = await client.start_session(snapshot=True)
        except Exception:
            session = None
        if session is not None:
            try:
                return {**await _dump_database(target, session), "snapshot": True}
            except PyMongoError as e:
                logger.warning(f"Point-in-time backup not possible ({e}); backing up collection by collection")
            finally:
                try:
                    await session.end_session()
                except Exception:
                    pass
        return {**await _dump_database(target, None), "snapshot": False}

    async def create_backup(kinds: list, by: str) -> dict:
        async with running:
            bid = str(uuid.uuid4())
            started = time.monotonic()
            written = await _dump_consistent(storage_file(_db_path(bid)))
            rec = await _register(bid, written, kinds, by, snapshot=written["snapshot"],
                                  seconds=round(time.monotonic() - started, 1))
            logger.info(f"Backup {rec['id']} {kinds} {rec['size']} bytes in {rec['seconds']} s "
                        f"(snapshot: {rec['snapshot']}), {rec['photos']['count']} photos")
            await audit_fn("backup", rec["id"], "create", {"username": by}, f"{'/'.join(kinds)} · {rec['photos']['count']} fotoğraf")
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

    async def _record(bid: str) -> dict:
        rec = await db.backups.find_one({"id": bid}, {"_id": 0})
        if not rec:
            raise HTTPException(status_code=404, detail="Yedek bulunamadı")
        return rec

    @router.get("/backups/settings")
    async def get_settings(current=Depends(get_current_user)):
        _admin(current)
        s = await _settings()
        root = mirror_dir()
        last = await db.backups.find_one({"mirror": {"$exists": True}}, {"_id": 0, "mirror": 1}, sort=[("created_at", -1)])
        return {**s, "local_now": _local_now(s).strftime("%Y-%m-%d %H:%M"),
                "mirror_dir": str(root) if root else None, "last_mirror": (last or {}).get("mirror")}

    @router.get("/backups/server-status")
    async def server_backup_status(current=Depends(get_current_user)):
        """State of the weekly full + daily incremental server backups (tools/backup_cli.py, run by
        the operating system's scheduler, never by this web server), read from their folder only.
        {"configured": false} until the first one ran. Admin only."""
        _admin(current)
        import backup_sets
        try:
            cfg = backup_sets.Config.from_env()
        except (KeyError, ValueError):
            return {"configured": False}
        return await asyncio.to_thread(backup_sets.summary, cfg)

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

    @router.post("/backups/import")
    async def import_backup(file: UploadFile = File(...), current=Depends(get_current_user)):
        """Registers a backup file from another server: a .zip package (database + photos)
        or a plain .json.gz database dump. Live data is not touched; restoring is a separate
        step that takes a safety backup first. Photos from a package are written right away
        (only the ones storage does not have), since they never overwrite anything."""
        _admin(current)
        head = await file.read(4)
        await file.seek(0)
        imported = None
        try:
            if head.startswith(b"PK"):
                raw, dump, imported = await asyncio.to_thread(read_package, file.file, storage_file)
            else:
                raw = await file.read()
                if not raw or len(raw) > MAX_IMPORT_BYTES:
                    raise HTTPException(status_code=400, detail="Dosya boş ya da çok büyük")
                dump = await asyncio.to_thread(load_dump, raw)
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(status_code=400, detail="Geçerli bir CCTV Nexus yedek dosyası değil (.zip veya .json.gz)")
        if "users" not in dump:
            raise HTTPException(status_code=400, detail="Yedekte kullanıcı tablosu yok, dosya eksik görünüyor")
        extra = {"source_name": (file.filename or "")[:200]}
        if imported is not None:
            extra["imported_photos"] = imported
        bid = str(uuid.uuid4())

        def _store() -> dict:
            put_object(_db_path(bid), raw, "application/gzip")
            return {"size": len(raw), "sha256": hashlib.sha256(raw).hexdigest(),
                    "counts": {k: len(v) for k, v in dump.items()}, "photo_paths": photo_paths(dump)}

        rec = await _register(bid, await asyncio.to_thread(_store), ["imported"], current.get("username", ""), **extra)
        logger.info(f"Backup imported as {rec['id']} ({len(raw)} bytes, photos: {imported})")
        await audit_fn("backup", rec["id"], "import", current, f"{(file.filename or '')[:80]} · {len(raw) // 1024} KB")
        return rec

    @router.get("/backups/{bid}/download")
    async def download_backup(bid: str, current=Depends(get_current_user)):
        """Database only (.json.gz)."""
        _admin(current)
        rec = await _record(bid)
        data, _ = await asyncio.to_thread(get_object, rec["storage_path"])
        name = f"yedek_{rec['created_at'][:16].replace(':', '-')}.json.gz"
        return Response(content=data, media_type="application/gzip",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @router.post("/backups/{bid}/package-ticket")
    async def package_ticket(bid: str, response: Response, current=Depends(get_current_user)):
        """Prepares a one-time download of the full package (database + photos). Packages can be
        several GB, so the browser downloads them directly. The download is authorized by a
        short-lived cookie that only this backup's package path can read: no token is put in
        an address or written to a log."""
        _admin(current)
        await _record(bid)
        path = f"/api/backups/{bid}/package"
        response.set_cookie(PKG_COOKIE, _issue_ticket(bid, current["id"]), max_age=TICKET_SECONDS,
                            path=path, httponly=True, samesite="strict", secure=secure_cookie)
        return {"path": f"backups/{bid}/package"}

    @router.get("/backups/{bid}/package")
    async def download_package(bid: str, request: Request):
        entry = _PKG_TICKETS.pop(request.cookies.get(PKG_COOKIE, ""), None)  # single use
        if not entry or entry["bid"] != bid or entry["exp"] < time.time():
            raise HTTPException(status_code=401, detail="İndirme süresi doldu. Yedek satırındaki İndir düğmesine tekrar basın.")
        user = await db.users.find_one({"id": entry["uid"]}, {"_id": 0, "role": 1, "username": 1})
        if not user or user.get("role") != "admin":
            raise HTTPException(status_code=403, detail="Admin only")
        rec = await _record(bid)
        tmp = storage_file(f"{app_name}/tmp/{uuid.uuid4()}.zip")
        tmp.parent.mkdir(parents=True, exist_ok=True)
        try:
            await asyncio.to_thread(write_package, tmp, storage_file(rec["storage_path"]), storage_file)
        except Exception:
            tmp.unlink(missing_ok=True)
            raise
        name = f"yedek_{rec['created_at'][:16].replace(':', '-')}_fotograflarla.zip"
        await audit_fn("backup", bid, "package-download", {"username": user.get("username", "") or entry["uid"]}, name)
        response = FileResponse(tmp, media_type="application/zip", filename=name,
                                background=BackgroundTask(tmp.unlink, missing_ok=True))
        response.delete_cookie(PKG_COOKIE, path=f"/api/backups/{bid}/package")
        return response

    @router.post("/backups/{bid}/restore")
    async def restore_backup(bid: str, current=Depends(get_current_user)):
        """Replaces the business data with the backup's content. The audit trail and the email
        log are never replaced. Lists that still hold real people's names are written with the
        fictional names. A safety backup of the current state is taken first, and both steps are
        recorded in the audit trail."""
        _admin(current)
        rec = await _record(bid)
        try:
            dump, name_report = await asyncio.to_thread(read_for_restore, storage_file(rec["storage_path"]))
        except Exception as e:
            logger.error(f"Restore of {bid}: backup file unreadable: {e}")
            raise HTTPException(status_code=409, detail="Yedek dosyası okunamıyor. Satırdaki Doğrula düğmesiyle kontrol edin; canlı veriye dokunulmadı.")
        restorable = [n for n in dump if n not in SKIP_COLLECTIONS and n not in RESTORE_PRESERVE and n in APP_COLLECTIONS]
        unknown = sorted(n for n in dump if n not in APP_COLLECTIONS and n not in SKIP_COLLECTIONS)
        if unknown:
            logger.warning(f"Restore of {bid}: collections the application does not use were skipped: {unknown}")
        await audit_fn("backup", bid, "restore-start", current, f"{rec['created_at'][:16].replace('T', ' ')} yedeğine dönüş")
        safety = await create_backup(["pre-restore"], current.get("username", ""))
        # Passwords are not taken back to the backup's: a password changed since then (for example
        # after a suspected misuse) stays changed, so an old password cannot return with a restore.
        creds = await db.users.find({}, {"_id": 0, "id": 1, "password_hash": 1, "pw_changed_at": 1,
                                         "must_change_password": 1}).to_list(None)
        kept_passwords = 0
        try:
            async with running:
                for name in restorable:
                    rows = dump[name]
                    await db[name].delete_many({})
                    if rows:
                        await db[name].insert_many(rows)
                if "users" in restorable:
                    for c in creds:
                        upd = {"$set": {k: c[k] for k in ("password_hash", "pw_changed_at") if k in c}}
                        if c.get("must_change_password"):
                            upd["$set"]["must_change_password"] = True
                        else:
                            upd["$unset"] = {"must_change_password": ""}
                        kept_passwords += (await db.users.update_one({"id": c["id"]}, upd)).matched_count
        except Exception as e:
            logger.error(f"Restore failed: {e}")
            await audit_fn("backup", bid, "restore-failed", current, f"güvenlik yedeği: {safety['id']}")
            raise HTTPException(status_code=500, detail="Geri yükleme yarıda kaldı. 'Geri yükleme öncesi' yedeğini geri yükleyerek eski haline dönebilirsiniz.")
        # Verification: every restored collection holds the number of records in the backup
        mismatch = {}
        for name in restorable:
            actual = await db[name].count_documents({})
            if actual != len(dump[name]):
                mismatch[name] = {"expected": len(dump[name]), "actual": actual}
        active = [r.get("storage_path") for r in dump.get("files") or [] if isinstance(r, dict) and not r.get("is_deleted")]
        stats = await asyncio.to_thread(photo_stats, [p for p in active if p], storage_file)
        verification = {"ok": not mismatch, "mismatch": mismatch, "missing_photos": stats["missing"]}
        await audit_fn("backup", bid, "restore", current,
                       f"güvenlik yedeği: {safety['id']} · doğrulama: {'tamam' if verification['ok'] else 'UYUŞMAZLIK'} · eksik fotoğraf: {stats['missing']} · isim eşleme: {name_report.get('changed', 0)}")
        return {"ok": True, "restored": rec["id"], "safety_backup": safety["id"],
                "missing_photos": stats["missing"], "name_policy": name_report, "verification": verification,
                "skipped_unknown_collections": unknown, "kept_current_passwords": kept_passwords}

    return router, BackupScheduler(run_scheduled)
