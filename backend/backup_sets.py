"""Weekly full + daily incremental backups, a photo vault, NAS and offline copies, verified restores.

Runs outside the web server (tools/backup_cli.py, started by the operating system's scheduler),
so a backup never slows the application down and a restore can be prepared while it runs.
The in-app daily backup (backup.py) is separate and keeps working as before.

Database (needs the replica set the server already runs as)
  full         mongodump --oplog of the MongoDB instance: one consistent point in time, t_full.
  incremental  the operation log (oplog) entries of the application database after the previous
               step, up to a moment Te the server guarantees is complete.
  Each step also records a digest (record count + SHA-256 per collection) read from the database
  AT that exact moment (snapshot read). A restored copy counts as correct only if it has exactly
  this digest.

Photos
  Photos never change once uploaded, so each one is copied into the vault once, with its SHA-256
  in the ledger (photos.jsonl). A full backup re-reads every vault file and compares it.

Restore
  Always into a throw-away staging MongoDB started by this tool (never the live one): the full,
  then the incrementals, optionally only up to a moment in time. The digest is compared after
  every step. Only a verified staging copy is copied into a target database.

Copies
  NAS and offline (removable) disks get new files only; every copied file is read back and its
  SHA-256 compared. Nothing is ever deleted from a copy or from the backup folder by this tool.

Layout of the backup folder (BACKUP_SETS_DIR) - copies have the same layout:
  sets/<chain>/full/            mongodump output        sets/<chain>/full.json       its manifest
  sets/<chain>/inc-0001/        oplog entries           sets/<chain>/inc-0001.json   its manifest
  photos/<storage path>         the photo vault         photos.jsonl                 vault ledger
  state.json                    last run, chain point, copies, drill result
"""
import gzip
import hashlib
import json
import logging
import os
import re
import shutil
import socket
import subprocess
import tempfile
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote
from zoneinfo import ZoneInfo

import bson
from bson import SON, json_util
from bson.codec_options import CodecOptions
from bson.int64 import Int64
from bson.raw_bson import RawBSONDocument
from bson.timestamp import Timestamp
from pymongo import MongoClient
from pymongo.errors import AutoReconnect, ConnectionFailure, OperationFailure, PyMongoError

import audit_chain

log = logging.getLogger("backup_sets")

FORMAT = 1
RAW = CodecOptions(document_class=RawBSONDocument)
# Never replaced when a restore is copied over an existing database: the record of what happened
PRESERVE_ON_REPLACE = ("audit_logs", "email_logs")
CAPACITY_LEVELS = ((90, "critical"), (80, "warn"), (70, "info"))
SNAPSHOT_GONE = (246, 26)  # SnapshotUnavailable (collection created after the moment), NamespaceNotFound
BACKEND = Path(__file__).resolve().parent
REPO = BACKEND.parent


class BackupError(Exception):
    pass


class NeedFull(BackupError):
    """An incremental is not possible (no chain, oplog gap, unsupported operations); take a full."""


# ---------------- small helpers ----------------

def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def ts_json(ts: Timestamp) -> dict:
    return {"t": ts.time, "i": ts.inc}


def ts_from(d: dict) -> Timestamp:
    return Timestamp(int(d["t"]), int(d["i"]))


def ts_iso(ts: Timestamp) -> str:
    return iso(datetime.fromtimestamp(ts.time, timezone.utc))


def mask_uri(uri: str) -> str:
    """mongodb://user:secret@host -> mongodb://user:***@host"""
    return re.sub(r"(mongodb(?:\+srv)?://[^:/@]+):[^@/]*@", r"\1:***@", uri or "")


def split_password(uri: str) -> tuple[str, str | None]:
    """Returns the URI without its password, and the password (or None). The tools get the
    password through a config file, so it never appears in a process list or a log."""
    m = re.match(r"^(mongodb(?:\+srv)?://)([^:@/]+):([^@/]*)@(.*)$", uri or "")
    if not m:
        return uri, None
    return f"{m.group(1)}{m.group(2)}@{m.group(4)}", unquote(m.group(3))


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def copy_hashed(src: Path, dst: Path) -> tuple[int, str]:
    """Copies a file through a .part name, hashing what is read; returns (size, sha256)."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".part")
    h = hashlib.sha256()
    size = 0
    with open(src, "rb") as fi, open(tmp, "wb") as fo:
        for chunk in iter(lambda: fi.read(1 << 20), b""):
            h.update(chunk)
            fo.write(chunk)
            size += len(chunk)
        fo.flush()
        os.fsync(fo.fileno())
    os.replace(tmp, dst)
    return size, h.hexdigest()


def write_json_atomic(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1, default=str)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def safe_join(base: Path, rel: str) -> Path | None:
    """base / rel, or None if rel could leave base: absolute paths, drive letters, "..", empty
    parts. Checked on the text only: resolving every path on the disk costs one system call per
    photo (measured: ~45 s for 55,000 photos on Windows)."""
    if not rel or "\x00" in rel or ":" in rel:
        return None
    parts = rel.replace("\\", "/").split("/")
    if any(p in ("", ".", "..") for p in parts):
        return None
    return base.joinpath(*parts)


def capacity(path: Path | None) -> dict | None:
    if path is None:
        return None
    probe = Path(path)
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    try:
        u = shutil.disk_usage(probe)
    except OSError as e:
        return {"path": str(path), "error": str(e), "level": "critical"}
    pct = round(u.used * 100 / u.total, 1) if u.total else 0.0
    level = next((name for limit, name in CAPACITY_LEVELS if pct >= limit), "ok")
    return {"path": str(path), "total_gb": round(u.total / 1024**3, 1), "free_gb": round(u.free / 1024**3, 1),
            "used_pct": pct, "level": level}


def volume_of(path: Path) -> str:
    """The drive (C:), network share (\\\\nas\\share) or, on Linux, the device a path lives on."""
    if os.name == "nt":
        drive = os.path.splitdrive(str(path))[0]
        return drive.upper() if drive else str(path)
    probe = Path(path)
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    return f"aygıt {os.stat(probe).st_dev}"


def same_volume(a: Path, b: Path) -> bool:
    try:
        return volume_of(a) == volume_of(b)
    except OSError:
        return False


def drive_info(path: Path) -> dict:
    """Windows only: drive type, label, file system and the physical disk number of the drive and
    of C: (read-only queries). {} elsewhere or when it cannot be told."""
    if os.name != "nt":
        return {}
    drive = os.path.splitdrive(str(path))[0]
    if not drive or drive.startswith("\\\\"):
        return {"type": "ağ klasörü"} if drive else {}
    import ctypes
    root = drive + "\\"
    kinds = {2: "çıkarılabilir disk", 3: "sabit disk (harici USB diskler de böyle görünebilir)", 4: "ağ sürücüsü",
             5: "CD/DVD", 6: "RAM disk"}
    info = {"type": kinds.get(ctypes.windll.kernel32.GetDriveTypeW(root), "bilinmiyor")}
    label, fs = ctypes.create_unicode_buffer(261), ctypes.create_unicode_buffer(261)
    if ctypes.windll.kernel32.GetVolumeInformationW(root, label, 261, None, None, None, fs, 261):
        info.update(label=label.value, filesystem=fs.value)
    try:
        letters = [drive[0], (os.environ.get("SystemDrive") or "C:")[0]]
        ps = "; ".join(f"(Get-Partition -DriveLetter {x} -ErrorAction SilentlyContinue).DiskNumber" for x in letters)
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=30)
        nums = [ln.strip() for ln in out.stdout.splitlines() if ln.strip()]
        if len(nums) == 2:
            info.update(disk=int(nums[0]), system_disk=int(nums[1]))
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return info


DISK_MARK = ".cctv-disk.json"


def check_target(cfg: "Config", target: Path, prepare: bool = False, label: str | None = None) -> dict:
    """Is a NAS folder or an external disk fit to hold the backup copies? Reachable, on another
    drive and physical disk than the live data, enough free space, writable (a test file is
    written, read back and removed). With prepare, the folder and a disk identity file are created
    (so two rotating disks can be told apart). Nothing else is written."""
    target = Path(target)
    rep = {"target": str(target), "checks": [], "ok": True}

    def add(name, ok, detail, blocking=True):
        rep["checks"].append({"check": name, "ok": ok, "detail": detail, "blocking": blocking})
        if not ok and blocking:
            rep["ok"] = False

    anchor = target if target.exists() else target.parent
    if not anchor.exists():
        add("erişim", False, "hedefe ulaşılamıyor (disk takılı değil ya da ağ klasörü kapalı)")
        return rep
    add("erişim", True, str(anchor))
    vol_t, vol_root, vol_data = volume_of(target), volume_of(cfg.root), volume_of(cfg.storage_dir)
    add("ayrı birim", vol_t not in (vol_root, vol_data), f"hedef {vol_t}, yedek klasörü {vol_root}, canlı veri {vol_data}")
    info = drive_info(target)
    if info:
        add("aygıt", True, f"{info.get('type')}" + (f", etiket '{info['label']}'" if info.get("label") else ""), blocking=False)
        if info.get("filesystem"):
            fat = info["filesystem"].upper() == "FAT32"
            add("dosya sistemi", not fat, info["filesystem"] + (" (4 GB dosya sınırı; NTFS veya exFAT önerilir)" if fat else ""), blocking=False)
        if "disk" in info:
            add("ayrı fiziksel disk", info["disk"] != info["system_disk"],
                f"hedef disk {info['disk']}, sistem/canlı veri diski {info['system_disk']}")
    need = sum(f.stat().st_size for f in cfg.root.rglob("*") if f.is_file()) if cfg.root.is_dir() else 0
    cap = capacity(target)
    if cap and "free_gb" in cap:
        enough = cap["free_gb"] * 1024**3 >= max(2 * need, 1024**3)
        add("boş alan", enough, f"{cap['free_gb']} GB boş / {cap['total_gb']} GB; yedek şu an {need / 1024**2:.1f} MB "
                                f"(en az 2 katı ve 1 GB istenir)")
    if prepare:
        target.mkdir(parents=True, exist_ok=True)
    probe_dir = target if target.exists() else anchor
    test = probe_dir / f".cctv-write-test-{uuid.uuid4().hex}"
    try:
        data = os.urandom(4 * 1024 * 1024)
        with open(test, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        ok = sha256_file(test) == hashlib.sha256(data).hexdigest()
        add("yazma ve geri okuma (4 MB, SHA-256)", ok, "tamam" if ok else "geri okunan veri farklı")
    except OSError as e:
        add("yazma ve geri okuma (4 MB, SHA-256)", False, f"yazılamıyor: {e}")
    finally:
        test.unlink(missing_ok=True)
    mark = target / DISK_MARK
    if prepare and target.is_dir() and not mark.exists():
        write_json_atomic(mark, {"id": uuid.uuid4().hex[:12], "label": label or info.get("label") or target.name,
                                 "prepared_at": iso(utcnow())})
    rep["disk"] = read_json(mark) if mark.is_file() else None
    return rep


def _pid_alive(pid: int) -> bool:
    if os.name == "nt":  # os.kill(pid, 0) would terminate the process on Windows
        import ctypes
        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        ok = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(handle)
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    try:
        os.kill(int(pid), 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


class RunLock:
    """Only one backup job at a time per backup folder (a stale lock of a dead process is taken over)."""

    def __init__(self, root: Path):
        self.path = root / "backup.lock"

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(2):
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                info = read_json(self.path, {}) or {}
                pid = info.get("pid")
                if pid and not _pid_alive(pid):
                    self.path.unlink(missing_ok=True)
                    continue
                raise BackupError(f"Başka bir yedekleme işi çalışıyor (işlem {pid}, başlangıç {info.get('at')}).")
            os.write(fd, json.dumps({"pid": os.getpid(), "at": iso(utcnow())}).encode())
            os.close(fd)
            return self
        raise BackupError("Yedekleme kilidi alınamadı.")

    def __exit__(self, *exc):
        self.path.unlink(missing_ok=True)


# ---------------- configuration ----------------

class Config:
    def __init__(self, mongo_uri: str, db_name: str, storage_dir: Path, root: Path, tools_dir: Path | None = None,
                 mongod: Path | None = None, nas_dir: Path | None = None, full_weekday: int = 6,
                 tz: str = "Europe/Nicosia", max_incremental_entries: int = 50_000):
        self.mongo_uri = mongo_uri
        self.db_name = db_name
        self.storage_dir = Path(storage_dir).resolve()
        self.root = Path(root).resolve()
        self.tools_dir = Path(tools_dir) if tools_dir else None
        self.mongod = Path(mongod) if mongod else None
        self.nas_dir = Path(nas_dir) if nas_dir else None
        self.full_weekday = full_weekday  # 0 = Monday ... 6 = Sunday; 7 = a full backup every night
        self.tz = ZoneInfo(tz)
        self.max_incremental_entries = max_incremental_entries  # more changes than this: full instead

    @classmethod
    def from_env(cls, env=None) -> "Config":
        env = os.environ if env is None else env
        exe = ".exe" if os.name == "nt" else ""
        tools = env.get("MONGO_TOOLS_DIR") or (REPO / ".local" / "mongodb-tools" / "bin")
        mongod = env.get("MONGOD_PATH") or (REPO / ".local" / "mongodb" / "bin" / f"mongod{exe}")
        return cls(
            mongo_uri=env.get("BACKUP_MONGO_URL") or env["MONGO_URL"],
            db_name=env["DB_NAME"],
            storage_dir=Path(env.get("STORAGE_DIR") or BACKEND / "storage"),
            root=Path(env.get("BACKUP_SETS_DIR") or BACKEND / "backup-sets"),
            tools_dir=Path(tools) if Path(tools).is_dir() else None,
            mongod=Path(mongod) if Path(mongod).is_file() else None,
            nas_dir=Path(env["BACKUP_MIRROR_DIR"]) if (env.get("BACKUP_MIRROR_DIR") or "").strip() else None,
            full_weekday=int(env.get("BACKUP_FULL_WEEKDAY", "6")),
            tz=env.get("BACKUP_TIMEZONE") or "Europe/Nicosia",
            max_incremental_entries=int(env.get("BACKUP_MAX_INCREMENTAL_ENTRIES", "50000")),
        )


# ---------------- MongoDB tools ----------------

class MongoTools:
    def __init__(self, tools_dir: Path | None, workdir: Path):
        self.dir = tools_dir
        self.workdir = workdir

    def exe(self, name: str) -> str:
        if self.dir:
            p = self.dir / (name + (".exe" if os.name == "nt" else ""))
            if p.is_file():
                return str(p)
        found = shutil.which(name)
        if not found:
            raise BackupError(f"{name} bulunamadı (MongoDB Database Tools kurulu olmalı; MONGO_TOOLS_DIR).")
        return found

    def version(self, name: str) -> str:
        p = subprocess.run([self.exe(name), "--version"], capture_output=True, text=True, encoding="utf-8", errors="replace")
        return (p.stdout or p.stderr).strip().splitlines()[0] if (p.stdout or p.stderr) else ""

    def run(self, name: str, uri: str, args: list, timeout: int | None = None) -> str:
        bare, password = split_password(uri)
        cmd = [self.exe(name), f"--uri={bare}"]
        cfg = None
        if password is not None:
            self.workdir.mkdir(parents=True, exist_ok=True)
            cfg = self.workdir / f"tool-{uuid.uuid4().hex}.yaml"
            cfg.write_text("password: '" + password.replace("'", "''") + "'\n", encoding="utf-8")
            try:
                os.chmod(cfg, 0o600)
            except OSError:
                pass
            cmd.append(f"--config={cfg}")
        try:
            p = subprocess.run(cmd + [str(a) for a in args], capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=timeout)
        finally:
            if cfg:
                cfg.unlink(missing_ok=True)
        out = (p.stdout or "") + (p.stderr or "")
        if p.returncode != 0:
            raise BackupError(f"{name} başarısız (çıkış {p.returncode}): {mask_uri(out[-1500:])}")
        return out


def iter_bson_file(path: Path):
    """Entries of a .bson file, gzip-compressed or not (mongodump --gzip keeps the oplog.bson name
    for compressed content), read one at a time."""
    with open(path, "rb") as f:
        gz = f.read(2) == b"\x1f\x8b"
    opener = gzip.open if gz else open
    with opener(path, "rb") as f:
        yield from bson.decode_file_iter(f)


def plain_copy(path: Path, dest: Path) -> Path:
    """Writes the uncompressed content of a (possibly gzip) file to dest."""
    with open(path, "rb") as f:
        gz = f.read(2) == b"\x1f\x8b"
    opener = gzip.open if gz else open
    with opener(path, "rb") as fi, open(dest, "wb") as fo:
        shutil.copyfileobj(fi, fo, 1 << 20)
    return dest


# ---------------- the database ----------------

class Source:
    """Reads from a MongoDB deployment; every read here is read-only."""

    def __init__(self, uri: str, db_name: str, timeout_ms: int = 15000):
        opts = {} if "serverSelectionTimeoutMS" in uri else {"serverSelectionTimeoutMS": timeout_ms}
        self.client = MongoClient(uri, appname="cctv-backup", **opts)
        self.db = self.client[db_name]
        self.db_name = db_name

    def close(self):
        self.client.close()

    def require_replica_set(self):
        hello = self.client.admin.command("hello")
        if not hello.get("setName"):
            raise BackupError("MongoDB replica set olarak çalışmıyor; artımlı yedek için gerekir (tools/mongo_replset.py).")
        if not hello.get("isWritablePrimary"):
            raise BackupError("Bağlanılan MongoDB birincil (primary) değil.")

    def oplog_bounds(self) -> tuple[Timestamp, Timestamp]:
        oplog = self.client.local["oplog.rs"]
        first = oplog.find_one({}, {"ts": 1}, sort=[("$natural", 1)])
        last = oplog.find_one({}, {"ts": 1}, sort=[("$natural", -1)])
        return first["ts"], last["ts"]

    def snapshot_time(self) -> Timestamp:
        """A moment up to which every write is committed and visible (chosen by the server)."""
        with self.client.start_session(causal_consistency=False) as s:
            reply = self.db.command(SON([("find", "users"), ("filter", {}), ("limit", 1), ("singleBatch", True),
                                         ("readConcern", {"level": "snapshot"})]), session=s)
            return reply["cursor"]["atClusterTime"]

    def read_at(self, coll: str, at: Timestamp, filter=None, projection=None, sort=None, limit=None,
                raw=True, batch=1000, dbname: str | None = None):
        """Documents of a collection as they were at cluster time `at` (in this database, or dbname)."""
        opts = RAW if raw else CodecOptions()
        db = self.client[dbname] if dbname else self.db
        with self.client.start_session(causal_consistency=False) as s:
            cmd = SON([("find", coll), ("filter", filter or {}), ("batchSize", batch)])
            if projection is not None:
                cmd["projection"] = projection
            if sort is not None:
                cmd["sort"] = sort
            if limit:
                cmd["limit"] = limit
            cmd["readConcern"] = {"level": "snapshot", "atClusterTime": at}
            reply = db.command(cmd, session=s, codec_options=opts)
            cur = reply["cursor"]
            cid = cur["id"]
            try:
                yield from cur["firstBatch"]
                while cid:
                    reply = db.command(SON([("getMore", Int64(cid)), ("collection", coll), ("batchSize", batch)]),
                                       session=s, codec_options=opts)
                    cur = reply["cursor"]
                    cid = cur["id"]
                    yield from cur["nextBatch"]
            finally:
                if cid:
                    try:
                        db.command("killCursors", coll, cursors=[Int64(cid)], session=s)
                    except PyMongoError:
                        pass

    def _docs(self, name: str, at: Timestamp | None):
        if at is not None:
            return self.read_at(name, at, sort=SON([("_id", 1)]))
        return self.db.get_collection(name, codec_options=RAW).find({}, sort=[("_id", 1)], batch_size=1000)

    def digest(self, at: Timestamp | None = None, exclude=()) -> dict:
        """Record count and SHA-256 of every non-empty collection (documents in _id order, exact
        BSON bytes), at cluster time `at` or now."""
        names = sorted(n for n in self.db.list_collection_names() if not n.startswith("system.") and n not in exclude)
        cols = {}
        for name in names:
            h, n = hashlib.sha256(), 0
            try:
                for d in self._docs(name, at):
                    h.update(d.raw)
                    n += 1
            except OperationFailure as e:
                if e.code in SNAPSHOT_GONE:
                    continue  # the collection did not exist yet at that moment
                raise
            if n:
                cols[name] = {"count": n, "sha256": h.hexdigest()}
        overall = hashlib.sha256(json.dumps(cols, sort_keys=True).encode()).hexdigest()
        return {"collections": cols, "sha256": overall}

    def canonical_digest(self, exclude=()) -> dict:
        """Like digest() but field-order independent; used only to explain a mismatch."""
        out = {}
        for name in sorted(n for n in self.db.list_collection_names() if not n.startswith("system.") and n not in exclude):
            h, n = hashlib.sha256(), 0
            for d in self.db[name].find({}, sort=[("_id", 1)]):
                h.update(json_util.dumps(d, sort_keys=True, json_options=json_util.CANONICAL_JSON_OPTIONS).encode())
                n += 1
            if n:
                out[name] = {"count": n, "sha256": h.hexdigest()}
        return out

    def indexes(self) -> dict:
        out = {}
        for name in sorted(n for n in self.db.list_collection_names() if not n.startswith("system.")):
            specs = sorted((ix["name"], json.dumps(list(ix["key"].items()))) for ix in self.db[name].list_indexes())
            out[name] = specs
        return out

    def layout(self) -> dict:
        """Every collection of the database, empty ones included, with its full index definitions
        and options. The record digest skips empty collections and says nothing about indexes;
        this covers them."""
        out = {}
        for info in self.db.list_collections():
            name = info["name"]
            if name.startswith("system."):
                continue
            specs = sorted(json.dumps({k: v for k, v in ix.items() if k not in ("v", "ns")}, sort_keys=True, default=str)
                           for ix in self.db[name].list_indexes())
            out[name] = {"indexes": specs, "options": json.dumps(info.get("options") or {}, sort_keys=True, default=str)}
        return dict(sorted(out.items()))

    def auth_digest(self, at: Timestamp | None = None) -> dict:
        """Record count and SHA-256 of the MongoDB users and roles (admin.system.users/roles), which
        the full backup carries once authentication is on. {} when there are none."""
        out = {}
        for name in ("system.users", "system.roles"):
            h, n = hashlib.sha256(), 0
            try:
                docs = self.read_at(name, at, sort=SON([("_id", 1)]), dbname="admin") if at is not None else \
                    self.client["admin"].get_collection(name, codec_options=RAW).find({}, sort=[("_id", 1)])
                for d in docs:
                    h.update(d.raw)
                    n += 1
            except OperationFailure as e:
                if e.code in SNAPSHOT_GONE:
                    continue
                raise
            if n:
                out[name] = {"count": n, "sha256": h.hexdigest()}
        return out

    def files_at(self, at: Timestamp) -> list[dict]:
        """Photo files the database refers to at that moment (originals with their recorded SHA-256, thumbnails)."""
        out = []
        try:
            rows = list(self.read_at("files", at, projection={"_id": 0, "storage_path": 1, "thumb_path": 1, "sha256": 1, "size": 1},
                                     raw=False))
        except OperationFailure as e:
            if e.code in SNAPSHOT_GONE:
                return out
            raise
        for d in rows:
            if d.get("storage_path"):
                out.append({"path": d["storage_path"], "sha256": d.get("sha256") or "", "kind": "photo"})
            if d.get("thumb_path"):
                out.append({"path": d["thumb_path"], "sha256": "", "kind": "thumb"})
        return out

    def audit_anchor_at(self, at: Timestamp) -> dict | None:
        """The newest chained audit entry at that moment: kept in every backup (and so on the NAS and
        offline disks), it lets a later check prove the audit trail was not rewritten afterwards."""
        try:
            rows = list(self.read_at("audit_logs", at, filter={"seq": {"$exists": True}},
                                     projection={"_id": 0, "seq": 1, "hash": 1, "at": 1}, sort=SON([("seq", -1)]),
                                     limit=1, raw=False))
        except OperationFailure as e:
            if e.code in SNAPSHOT_GONE:
                return None
            raise
        return rows[0] if rows else None

    def ours(self) -> dict:
        return {"$regex": "^" + re.escape(self.db_name) + r"\."}

    def oplog_query(self, after: Timestamp, upto: Timestamp) -> dict:
        """The oplog entries of this database. Since MongoDB 6, a delete_many is logged as ONE
        applyOps entry under admin.$cmd (batched deletes), not under the database's own name:
        those entries are part of the database's history and must be included."""
        return {"ts": {"$gt": after, "$lte": upto},
                "$or": [{"ns": self.ours()}, {"ns": "admin.$cmd", "o.applyOps.ns": self.ours()}]}

    def unsupported_ops(self, after: Timestamp, upto: Timestamp) -> int:
        """Entries an incremental of one database cannot carry safely: multi-entry or prepared
        transactions, and applyOps entries that mix this database with others. The application uses
        neither; if any show up, a full backup is taken instead."""
        q = {"ts": {"$gt": after, "$lte": upto}, "ns": "admin.$cmd", "$or": [
            {"o.applyOps.ns": self.ours(), "o.applyOps": {"$elemMatch": {"ns": {"$not": self.ours()}}}},
            {"o.partialTxn": True}, {"partialTxn": True}, {"o.prepare": True}, {"prepare": True},
            {"o.commitTransaction": {"$exists": True}}, {"o.abortTransaction": {"$exists": True}}]}
        return self.client.local["oplog.rs"].count_documents(q)

    def entry_is_ours(self, e: dict) -> bool:
        prefix = self.db_name + "."
        if e.get("ns", "").startswith(prefix):
            return True
        inner = (e.get("o") or {}).get("applyOps") if e.get("ns") == "admin.$cmd" else None
        return bool(inner) and all(op.get("ns", "").startswith(prefix) for op in inner)


# ---------------- photo vault ----------------

class Vault:
    def __init__(self, root: Path):
        self.root = root
        self.dir = root / "photos"
        self.ledger_path = root / "photos.jsonl"

    def ledger(self) -> dict:
        led = {}
        try:
            with open(self.ledger_path, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        row = json.loads(line)
                        led[row["path"]] = row
        except FileNotFoundError:
            pass
        return led

    def _append(self, rows: list):
        if not rows:
            return
        self.root.mkdir(parents=True, exist_ok=True)
        with open(self.ledger_path, "a", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())

    @staticmethod
    def _listing(folder: Path | None) -> dict:
        try:
            with os.scandir(folder) as it:
                return {e.name: e.stat().st_size for e in it if e.is_file()}
        except (FileNotFoundError, NotADirectoryError, TypeError):
            return {}

    def sync(self, files: list, storage_dir: Path, chain: str = "", step: int = 0) -> dict:
        """Copies every referenced photo the vault does not have yet (or has with another size)."""
        led = self.ledger()
        src_base, dst_base = storage_dir.resolve(), self.dir.resolve()
        rows, missing, mismatch = [], [], []
        present = invalid = copied_bytes = 0
        seen = set()
        groups: dict = {}
        for f in files:
            p = f["path"]
            if p in seen:
                continue
            seen.add(p)
            groups.setdefault(p.rpartition("/")[0], []).append(f)
        for folder, items in groups.items():
            dst_list = self._listing(safe_join(dst_base, folder)) if folder else {}
            src_list = None
            for f in items:
                p = f["path"]
                name = p.rpartition("/")[2]
                src, dst = safe_join(src_base, p), safe_join(dst_base, p)
                if src is None or dst is None:
                    invalid += 1
                    continue
                known = led.get(p)
                if known and dst_list.get(name) == known["size"]:
                    present += 1
                    continue
                if src_list is None:
                    src_list = self._listing(src.parent)
                if name not in src_list:
                    missing.append(p)
                    continue
                size, sha = copy_hashed(src, dst)
                if f.get("sha256") and f["sha256"] != sha:
                    mismatch.append(p)  # the file on the server no longer matches what was uploaded
                rows.append({"path": p, "size": size, "sha256": sha, "added": iso(utcnow()), "chain": chain, "step": step,
                             "recorded_sha256_ok": (f["sha256"] == sha) if f.get("sha256") else None})
                copied_bytes += size
        self._append(rows)
        return {"referenced": len(seen), "copied": len(rows), "bytes_copied": copied_bytes, "already_in_vault": present,
                "missing_on_server": len(missing), "missing_examples": missing[:20], "invalid_paths": invalid,
                "changed_since_upload": mismatch[:50], "changed_since_upload_count": len(mismatch)}

    def verify(self, deep: bool = True, storage_dir: Path | None = None, heal: bool = False, sample: int | None = None) -> dict:
        """Checks every vault file against the ledger: size (fast) or SHA-256 (deep). With heal, a
        damaged or missing file is copied again from the server if the server's copy still has the
        recorded SHA-256. With sample, only that many randomly chosen files are checked."""
        led = self.ledger()
        if sample is not None and len(led) > sample:
            import random
            led = {p: led[p] for p in random.sample(sorted(led), sample)}
        base = self.dir.resolve()
        src_base = storage_dir.resolve() if storage_dir else None
        damaged, missing, healed = [], [], []
        ok = 0
        by_folder: dict = {}
        for p in led:
            by_folder.setdefault(p.rpartition("/")[0], []).append(p)
        for folder, paths in by_folder.items():
            listing = self._listing(safe_join(base, folder)) if folder else {}
            for p in paths:
                row = led[p]
                f = safe_join(base, p)
                size = listing.get(p.rpartition("/")[2])
                good = f is not None and size == row["size"] and (not deep or sha256_file(f) == row["sha256"])
                if good:
                    ok += 1
                    continue
                (missing if size is None else damaged).append(p)
                if heal and src_base is not None and f is not None:
                    src = safe_join(src_base, p)
                    if src is not None and src.is_file() and sha256_file(src) == row["sha256"]:
                        copy_hashed(src, f)
                        healed.append(p)
        return {"files": len(led), "ok": ok, "damaged": len(damaged), "missing": len(missing), "healed": len(healed),
                "damaged_examples": damaged[:20], "missing_examples": missing[:20], "deep": deep, "sampled": sample is not None}

    def restore_to(self, target_storage: Path, paths=None) -> dict:
        """Copies vault photos into a storage folder (only those it lacks or has with another
        size) and checks each copy's SHA-256 against the ledger."""
        led = self.ledger()
        base, tbase = self.dir.resolve(), Path(target_storage).resolve()
        wanted = list(led) if paths is None else [p for p in dict.fromkeys(paths) if p in led]
        not_in_vault = [] if paths is None else [p for p in dict.fromkeys(paths) if p not in led]
        copied = present = bad = 0
        bad_examples = []
        for p in wanted:
            src, dst = safe_join(base, p), safe_join(tbase, p)
            if src is None or dst is None:
                continue
            row = led[p]
            if dst.is_file() and dst.stat().st_size == row["size"] and sha256_file(dst) == row["sha256"]:
                present += 1
                continue
            _, sha = copy_hashed(src, dst)
            if sha != row["sha256"]:
                bad += 1
                bad_examples.append(p)
            else:
                copied += 1
        return {"wanted": len(wanted), "copied": copied, "already_there": present, "bad_copies": bad,
                "bad_examples": bad_examples[:20], "not_in_vault": len(not_in_vault), "not_in_vault_examples": not_in_vault[:20]}


# ---------------- manifests and chains ----------------

def files_manifest(base: Path, folder: Path) -> list[dict]:
    out = []
    for f in sorted(p for p in folder.rglob("*") if p.is_file()):
        out.append({"path": f.relative_to(base).as_posix(), "size": f.stat().st_size, "sha256": sha256_file(f)})
    return out


def load_state(root: Path) -> dict:
    return read_json(root / "state.json", {}) or {}


def save_state(root: Path, **changes) -> dict:
    state = load_state(root)
    state.update(changes)
    state["format"] = FORMAT
    write_json_atomic(root / "state.json", state)
    return state


def manifest_digest(m: dict) -> str:
    """SHA-256 of a manifest's own content, stored in it: a manifest that was changed (even one that
    still reads as valid JSON) no longer matches."""
    body = {k: v for k, v in m.items() if k != "self_sha256"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def _read_manifest(path: Path, kind: str, step: int) -> dict | None:
    try:
        return read_json(path)
    except (ValueError, UnicodeDecodeError):
        return {"_unreadable": path.name, "kind": kind, "step": step}


def chain_steps(root: Path, chain: str) -> list[dict]:
    d = root / "sets" / chain
    steps = []
    full = _read_manifest(d / "full.json", "full", 0)
    if full:
        steps.append(full)
    for m in sorted(d.glob("inc-*.json")):
        step = int(m.stem.split("-")[1]) if m.stem.split("-")[1].isdigit() else -1
        steps.append(_read_manifest(m, "incremental", step))
    return steps


def chains(root: Path) -> list[str]:
    sets = root / "sets"
    return sorted(p.name for p in sets.iterdir() if p.is_dir()) if sets.is_dir() else []


TMP_MAX_AGE = 6 * 3600


def _remove(p: Path):
    if p.is_dir():
        shutil.rmtree(p, ignore_errors=True)
    else:
        p.unlink(missing_ok=True)


def clean_leftovers(root: Path) -> list[str]:
    """Removes what an interrupted run (power cut, killed process) left behind: unfinished steps
    (*.part, or a step folder that never got its description file), chain folders that never got
    their full backup, and temporary files older than 6 hours. Finished backups are never touched.
    Called by the backup runs while they hold the lock."""
    removed = []
    sets = root / "sets"
    for chain_dir in (sorted(p for p in sets.iterdir() if p.is_dir()) if sets.is_dir() else []):
        names = {p.name for p in chain_dir.iterdir()}
        for p in sorted(chain_dir.iterdir()):
            if p.name.endswith(".part") or (p.is_dir() and f"{p.name}.json" not in names):
                _remove(p)
                removed.append(f"sets/{chain_dir.name}/{p.name}")
        if not any(chain_dir.iterdir()):
            chain_dir.rmdir()
            removed.append(f"sets/{chain_dir.name}")
    tmp = root / "tmp"
    if tmp.is_dir():
        cutoff = time.time() - TMP_MAX_AGE
        for p in tmp.iterdir():
            try:
                if p.stat().st_mtime < cutoff:
                    _remove(p)
                    removed.append(f"tmp/{p.name}")
            except OSError:
                pass
    return removed


def verify_steps(root: Path, chain: str, steps: list[dict], deep: bool = True) -> list[str]:
    """Problems found in a chain: missing or changed files, broken continuity."""
    problems = []
    if not steps or steps[0].get("kind") != "full":
        return [f"{chain}: tam yedek (full.json) yok"]
    base = root / "sets" / chain
    for i, m in enumerate(steps):
        label = f"{chain}/{'full' if m['kind'] == 'full' else 'inc-%04d' % m['step']}"
        if m.get("_unreadable"):
            problems.append(f"{label}: açıklama dosyası ({m['_unreadable']}) okunamıyor, bozulmuş")
            continue
        if "self_sha256" in m and manifest_digest(m) != m["self_sha256"]:
            problems.append(f"{label}: açıklama dosyası değiştirilmiş/bozulmuş (kendi SHA-256'sı tutmuyor)")
        if m.get("step") != i:
            problems.append(f"{label}: adım numarası {m.get('step')}, beklenen {i} (eksik artımlı yedek)")
        if i and m.get("from_ts") != steps[i - 1].get("ts"):
            problems.append(f"{label}: zincir kopuk (başlangıç önceki adımın bitişine eşit değil)")
        for f in m.get("files", []):
            p = base / f["path"]
            if not p.is_file():
                problems.append(f"{label}: dosya yok: {f['path']}")
            elif p.stat().st_size != f["size"]:
                problems.append(f"{label}: boyut farklı: {f['path']}")
            elif deep and sha256_file(p) != f["sha256"]:
                problems.append(f"{label}: SHA-256 farklı (dosya bozulmuş/değişmiş): {f['path']}")
    return problems


def verify_root(root: Path, deep: bool = True, deep_photos: bool = False) -> dict:
    """Checks a backup folder or a NAS/offline copy of it; needs no database."""
    root = Path(root)
    report = {"root": str(root), "chains": [], "problems": []}
    if not root.is_dir():
        report["problems"].append("klasör bulunamadı")
        report["ok"] = False
        return report
    for chain in chains(root):
        steps = chain_steps(root, chain)
        problems = verify_steps(root, chain, steps, deep=deep)
        report["chains"].append({"chain": chain, "steps": len(steps), "ok": not problems,
                                 "from": steps[0].get("ts_iso") if steps else None,
                                 "to": steps[-1].get("ts_iso") if steps else None})
        report["problems"] += problems
    vault = Vault(root).verify(deep=deep_photos)
    report["photos"] = vault
    if vault["damaged"] or vault["missing"]:
        report["problems"].append(f"fotoğraf kasası: {vault['damaged']} bozuk, {vault['missing']} eksik dosya")
    report["ok"] = not report["problems"]
    return report


# ---------------- backups ----------------

def _finish_step(cfg: Config, src: Source, chain: str, step: int, kind: str, at: Timestamp, work: Path, final: Path,
                 manifest: dict, started: float, deep_vault: bool) -> dict:
    t = time.monotonic()
    try:
        manifest["digest"] = src.digest(at)
    except OperationFailure as e:  # e.g. the dump took longer than the server keeps history
        manifest["digest"] = None
        manifest["digest_error"] = str(e)[:300]
    manifest["digest_seconds"] = round(time.monotonic() - t, 2)
    manifest["audit_anchor"] = src.audit_anchor_at(at)
    manifest["layout"] = src.layout()  # collections incl. empty ones, index definitions, options
    if kind == "full":  # users and roles travel only in the full backup (admin database)
        manifest["auth"] = src.auth_digest(at)
    t = time.monotonic()
    vault = Vault(cfg.root)
    manifest["photos"] = vault.sync(src.files_at(at), cfg.storage_dir, chain, step)
    if deep_vault:
        manifest["vault_check"] = vault.verify(deep=True, storage_dir=cfg.storage_dir, heal=True)
    manifest["photo_seconds"] = round(time.monotonic() - t, 2)
    os.replace(work, final)
    base = cfg.root / "sets" / chain
    manifest["files"] = files_manifest(base, final)
    manifest["size"] = sum(f["size"] for f in manifest["files"])
    manifest["finished_at"] = iso(utcnow())
    manifest["seconds"] = round(time.monotonic() - started, 2)
    manifest["self_sha256"] = manifest_digest(manifest)
    name = "full.json" if kind == "full" else f"inc-{step:04d}.json"
    write_json_atomic(base / name, manifest)
    return manifest


def run_full(cfg: Config, reason: str = "", deep_vault: bool = True) -> dict:
    """mongodump --oplog of the instance, the digest at its point in time, the photo vault."""
    tools = MongoTools(cfg.tools_dir, cfg.root / "tmp")
    with RunLock(cfg.root):
        leftovers = clean_leftovers(cfg.root)
        src = Source(cfg.mongo_uri, cfg.db_name)
        try:
            src.require_replica_set()
            started = time.monotonic()
            chain = utcnow().strftime("%Y%m%dT%H%M%SZ")
            while (cfg.root / "sets" / chain / "full").exists():  # two fulls within one second
                time.sleep(1)
                chain = utcnow().strftime("%Y%m%dT%H%M%SZ")
            base = cfg.root / "sets" / chain
            work = base / "full.part"
            if work.exists():
                shutil.rmtree(work)
            base.mkdir(parents=True, exist_ok=True)
            try:
                tools.run("mongodump", cfg.mongo_uri, ["--oplog", "--gzip", f"--out={work}"])
                dump_seconds = round(time.monotonic() - started, 2)
                last = None
                n = 0
                for e in iter_bson_file(work / "oplog.bson"):
                    last, n = e, n + 1
                if last is None:
                    raise BackupError("mongodump --oplog boş bir oplog üretti; tutarlı an belirlenemedi.")
                at = last["ts"]
                manifest = {
                    "format": FORMAT, "kind": "full", "chain": chain, "step": 0, "reason": reason, "db": cfg.db_name,
                    "source": mask_uri(cfg.mongo_uri), "created_at": iso(utcnow()), "ts": ts_json(at), "ts_iso": ts_iso(at),
                    "oplog_entries_during_dump": n, "dump_seconds": dump_seconds, "tool": tools.version("mongodump"),
                    "cleaned_leftovers": leftovers,
                }
                manifest = _finish_step(cfg, src, chain, 0, "full", at, work, base / "full", manifest, started, deep_vault)
            except BaseException:
                if not (base / "full.json").exists():  # nothing half-written stays behind
                    shutil.rmtree(base, ignore_errors=True)
                raise
            save_state(cfg.root, db=cfg.db_name, chain=chain, step=0, last_ts=ts_json(at), last_ts_iso=ts_iso(at),
                       last_full={"chain": chain, "at": manifest["finished_at"], "size": manifest["size"],
                                  "seconds": manifest["seconds"], "reason": reason},
                       last_run={"kind": "full", "ok": True, "at": manifest["finished_at"], "chain": chain}, last_error=None)
            return manifest
        finally:
            src.close()


def run_incremental(cfg: Config, max_entries: int | None = None) -> dict:
    """The oplog entries of the application database since the previous step. With max_entries,
    a day with more changes than that (for example the whole database restored from inside the
    application) is refused (NeedFull): a full backup of the same data restores in seconds,
    replaying that many changes takes many minutes."""
    tools = MongoTools(cfg.tools_dir, cfg.root / "tmp")
    with RunLock(cfg.root):
        leftovers = clean_leftovers(cfg.root)
        state = load_state(cfg.root)
        chain = state.get("chain")
        if not chain or not (cfg.root / "sets" / chain / "full.json").is_file():
            raise NeedFull("henüz tam yedek yok")
        if state.get("db") != cfg.db_name:
            raise NeedFull("zincir başka bir veritabanına ait")
        src = Source(cfg.mongo_uri, cfg.db_name)
        try:
            src.require_replica_set()
            started = time.monotonic()
            after = ts_from(state["last_ts"])
            oldest, _ = src.oplog_bounds()
            if oldest > after:
                raise NeedFull(f"oplog artık {ts_iso(after)} anını içermiyor (en eski kayıt {ts_iso(oldest)}); zincir kopardı")
            upto = src.snapshot_time()
            if upto < after:
                upto = after
            if src.unsupported_ops(after, upto):
                raise NeedFull("oplog'da işlem (transaction) kaydı var; artımlı yedek güvenli değil")
            if max_entries:
                pending = src.client.local["oplog.rs"].count_documents(src.oplog_query(after, upto))
                if pending > max_entries:
                    raise NeedFull(f"son yedekten beri {pending} değişiklik var; tam yedek çok daha hızlı geri yüklenir")
            step = int(state.get("step", 0)) + 1
            base = cfg.root / "sets" / chain
            name = f"inc-{step:04d}"
            work = base / (name + ".part")
            if work.exists():
                shutil.rmtree(work)
            work.mkdir(parents=True)
            try:
                query = work / "query.json"
                query.write_text(json_util.dumps(src.oplog_query(after, upto)), encoding="utf-8")
                tools.run("mongodump", cfg.mongo_uri, ["--db=local", "--collection=oplog.rs", f"--queryFile={query}",
                                                       "--gzip", f"--out={work}"])
                query.unlink()
                entries, ops, batched, first, last, outside = 0, 0, 0, None, None, 0
                dumped = work / "local" / "oplog.rs.bson.gz"
                if dumped.exists():
                    for e in iter_bson_file(dumped):
                        entries += 1
                        inner = (e.get("o") or {}).get("applyOps") if e.get("ns") == "admin.$cmd" else None
                        ops += len(inner) if inner else 1
                        batched += 1 if inner else 0
                        first = first or e
                        last = e
                        if not (after < e["ts"] <= upto) or not src.entry_is_ours(e):
                            outside += 1
                if outside:
                    raise BackupError(f"oplog dökümünde aralık dışı {outside} kayıt var; artımlı yedek kaydedilmedi")
                manifest = {
                    "format": FORMAT, "kind": "incremental", "chain": chain, "step": step, "db": cfg.db_name,
                    "source": mask_uri(cfg.mongo_uri), "created_at": iso(utcnow()),
                    "from_ts": ts_json(after), "from_iso": ts_iso(after), "ts": ts_json(upto), "ts_iso": ts_iso(upto),
                    "entries": entries, "operations": ops, "batched_entries": batched,
                    "first_wall": iso(first["wall"]) if first and first.get("wall") else None,
                    "last_wall": iso(last["wall"]) if last and last.get("wall") else None,
                    "oplog_oldest_iso": ts_iso(oldest), "tool": tools.version("mongodump"), "cleaned_leftovers": leftovers,
                }
                manifest = _finish_step(cfg, src, chain, step, "incremental", upto, work, base / name, manifest, started, False)
            except BaseException:
                shutil.rmtree(work, ignore_errors=True)  # nothing half-written stays behind
                if not (base / f"{name}.json").exists():
                    shutil.rmtree(base / name, ignore_errors=True)
                raise
            save_state(cfg.root, step=step, last_ts=ts_json(upto), last_ts_iso=ts_iso(upto),
                       last_incremental={"chain": chain, "step": step, "at": manifest["finished_at"], "entries": entries,
                                         "size": manifest["size"], "seconds": manifest["seconds"]},
                       last_run={"kind": "incremental", "ok": True, "at": manifest["finished_at"], "chain": chain, "step": step},
                       last_error=None)
            return manifest
        finally:
            src.close()


def decide(state: dict, now_local: datetime, full_weekday: int) -> str | None:
    """Why the next scheduled run must be a full backup (None: an incremental will do)."""
    if not state.get("chain"):
        return "ilk tam yedek"
    if full_weekday == 7:  # setting: a full backup every night, no incremental chain
        return "her gece tam yedek ayarı"
    last_full = state.get("last_full") or {}
    try:
        full_at = datetime.fromisoformat(last_full["at"])
    except (KeyError, TypeError, ValueError):
        return "son tam yedeğin zamanı bilinmiyor"
    if now_local.weekday() == full_weekday and full_at.astimezone(now_local.tzinfo).date() != now_local.date():
        return "haftalık tam yedek günü"
    if now_local - full_at > timedelta(days=7, hours=12):
        return "son tam yedek 7 günden eski"
    return None


def run_scheduled(cfg: Config, now: datetime | None = None) -> dict:
    """What the daily scheduled task runs: a full on the weekly day (or when the chain cannot be
    continued), otherwise an incremental."""
    now_local = (now or utcnow()).astimezone(cfg.tz)
    reason = decide(load_state(cfg.root), now_local, cfg.full_weekday)
    try:
        if reason:
            return run_full(cfg, reason)
        try:
            return run_incremental(cfg, max_entries=cfg.max_incremental_entries)
        except NeedFull as e:
            return run_full(cfg, f"artımlı yerine tam: {e}")
    except Exception as e:
        save_state(cfg.root, last_error={"at": iso(utcnow()), "message": mask_uri(str(e))[:500]},
                   last_run={"kind": "full" if reason else "incremental", "ok": False, "at": iso(utcnow())})
        raise


# ---------------- staging MongoDB and restore ----------------

def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Staging:
    """A throw-away single-node MongoDB in its own temporary folder, only on 127.0.0.1."""

    def __init__(self, mongod: Path, workdir: Path, port: int | None = None):
        if not mongod or not Path(mongod).is_file():
            raise BackupError("Geçici geri yükleme için mongod bulunamadı (MONGOD_PATH).")
        self.mongod = str(mongod)
        self.port = port or free_port()
        self.dir = Path(tempfile.mkdtemp(prefix="staging-", dir=workdir))
        self.proc = None

    @property
    def uri(self) -> str:
        return f"mongodb://127.0.0.1:{self.port}/?directConnection=true"

    def start(self) -> "Staging":
        (self.dir / "db").mkdir(exist_ok=True)
        args = [self.mongod, "--dbpath", str(self.dir / "db"), "--port", str(self.port), "--bind_ip", "127.0.0.1",
                "--replSet", "staging", "--wiredTigerCacheSizeGB", "0.25", "--oplogSize", "1024"]
        self.proc = subprocess.Popen(args, stdout=open(self.dir / "mongod.log", "ab"), stderr=subprocess.STDOUT)
        c = MongoClient(self.uri, serverSelectionTimeoutMS=2000)
        deadline = time.time() + 90
        while True:
            try:
                c.admin.command("ping")
                break
            except (ConnectionFailure, OperationFailure):
                if self.proc.poll() is not None or time.time() > deadline:
                    raise BackupError("Geçici MongoDB başlatılamadı (mongod.log).")
                time.sleep(0.5)
        try:
            c.admin.command("replSetInitiate", {"_id": "staging", "members": [{"_id": 0, "host": f"127.0.0.1:{self.port}"}]})
        except OperationFailure as e:
            if e.code != 23:
                raise
        while not c.admin.command("hello").get("isWritablePrimary"):
            time.sleep(0.3)
        c.close()
        return self

    def stop(self, remove: bool = True):
        if self.proc and self.proc.poll() is None:
            try:
                MongoClient(self.uri, serverSelectionTimeoutMS=3000).admin.command("shutdown")
            except (AutoReconnect, ConnectionFailure, OperationFailure):
                pass
            try:
                self.proc.wait(timeout=60)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None
        if remove:
            shutil.rmtree(self.dir, ignore_errors=True)


def compare_layout(expected: dict | None, actual: dict) -> dict:
    """Collections (empty ones included), index definitions and options, as recorded at backup
    time vs. found after the restore."""
    if not expected:
        return {"ok": None, "note": "bu yedekte yapı kaydı yok (eski biçim)"}
    diff = []
    for name in sorted(set(expected) | set(actual)):
        e, a = expected.get(name), actual.get(name)
        if e is None:
            diff.append(f"{name}: yedekte yok, geri yüklenende var")
        elif a is None:
            diff.append(f"{name}: geri yüklenende YOK")
        else:
            if e["indexes"] != a["indexes"]:
                diff.append(f"{name}: indeks tanımları farklı ({len(e['indexes'])} -> {len(a['indexes'])})")
            if e["options"] != a["options"]:
                diff.append(f"{name}: koleksiyon seçenekleri farklı")
    return {"ok": not diff, "differences": diff, "collections": len(expected)}


def compare_digests(expected: dict | None, actual: dict) -> dict:
    if not expected:
        return {"ok": None, "note": "bu adım için özet kaydı yok"}
    exp, act = expected["collections"], actual["collections"]
    diff = {}
    for name in sorted(set(exp) | set(act)):
        if exp.get(name) != act.get(name):
            diff[name] = {"expected": exp.get(name), "actual": act.get(name)}
    return {"ok": not diff, "differences": diff}


def pitr_limit(entries_file: Path, until: datetime) -> tuple[Timestamp | None, int]:
    """The first entry written after `until` (replay stops before it; --oplogLimit is exclusive)
    and how many entries come before it."""
    n = 0
    for e in iter_bson_file(entries_file):
        wall = e.get("wall")
        if wall is not None and wall.replace(tzinfo=timezone.utc) > until:
            return e["ts"], n
        n += 1
    return None, n


def restore_to_staging(cfg: Config, chain: str | None = None, until: datetime | None = None,
                       until_step: int | None = None, root: Path | None = None, staging: Staging | None = None) -> tuple[Staging, dict]:
    """Restores a chain into a fresh staging MongoDB and checks the digest after every step.
    Returns the running staging instance (the caller stops it) and a report."""
    root = Path(root or cfg.root)
    chain = chain or (chains(root) or [None])[-1]
    if not chain:
        raise BackupError("Geri yüklenecek yedek zinciri yok.")
    steps = chain_steps(root, chain)
    problems = verify_steps(root, chain, steps, deep=True)
    if problems:
        raise BackupError("Yedek zinciri doğrulanamadı, geri yükleme yapılmadı: " + "; ".join(problems[:5]))
    full_at = datetime.fromisoformat(steps[0]["ts_iso"])
    if until is not None and until < full_at:
        raise BackupError(f"Bu zincir en erken {steps[0]['ts_iso']} anına dönebilir.")
    work = cfg.root / "tmp"
    work.mkdir(parents=True, exist_ok=True)
    tools = MongoTools(cfg.tools_dir, work)
    staging = staging or Staging(cfg.mongod, work).start()
    report = {"chain": chain, "steps": [], "until": iso(until) if until else None, "ok": True}
    started = time.monotonic()
    try:
        base = root / "sets" / chain
        tools.run("mongorestore", staging.uri, ["--gzip", "--oplogReplay", f"--dir={base / 'full'}"])
        db = Source(staging.uri, cfg.db_name)

        def checks(m: dict, auth: bool = False) -> dict:
            """Records (digest), collections + indexes (layout), users/roles after the full."""
            out = {"digest": compare_digests(m.get("digest"), db.digest()), "layout": compare_layout(m.get("layout"), db.layout())}
            if auth:
                exp = m.get("auth")
                got = db.auth_digest()
                out["auth"] = {"ok": None, "note": "eski biçim"} if exp is None else {"ok": exp == got, "users": (exp.get("system.users") or {}).get("count", 0)}
            report["ok"] &= all(v.get("ok") is not False for v in out.values())
            return out

        try:
            report["steps"].append({"step": 0, "kind": "full", "ts_iso": steps[0]["ts_iso"], **checks(steps[0], auth=True)})
            empty = Path(tempfile.mkdtemp(prefix="empty-", dir=work))
            for m in steps[1:]:
                if until_step is not None and m["step"] > until_step:
                    break
                src_file = base / f"inc-{m['step']:04d}" / "local" / "oplog.rs.bson.gz"
                if not src_file.exists():  # no entries in this step
                    report["steps"].append({"step": m["step"], "entries": 0, **checks(m)})
                    continue
                plain = plain_copy(src_file, work / f"replay-{uuid.uuid4().hex}.bson")
                try:
                    limit, applied = (None, m["entries"])
                    if until is not None:
                        limit, applied = pitr_limit(plain, until)
                    args = ["--oplogReplay", f"--oplogFile={plain}", f"--dir={empty}"]
                    if limit is not None:
                        args.append(f"--oplogLimit={limit.time}:{limit.inc}")
                    tools.run("mongorestore", staging.uri, args)
                finally:
                    plain.unlink(missing_ok=True)
                if limit is not None:
                    report["steps"].append({"step": m["step"], "entries": applied, "stopped_at": iso(until),
                                            "digest": {"ok": None, "note": "ara an; kayıtlı özet adım sonu içindir"}})
                    break
                report["steps"].append({"step": m["step"], "entries": m["entries"], "ts_iso": m["ts_iso"], **checks(m)})
                if until is not None and datetime.fromisoformat(m["ts_iso"]) >= until:
                    break
            shutil.rmtree(empty, ignore_errors=True)
            report["counts"] = {k: v["count"] for k, v in db.digest()["collections"].items()}
        finally:
            db.close()
    except Exception:
        staging.stop()
        raise
    report["seconds"] = round(time.monotonic() - started, 2)
    return staging, report


def apply_to_target(cfg: Config, staging_uri: str, target_uri: str, target_db: str, mode: str, actor: str,
                    note: str = "") -> dict:
    """Copies the application database from a verified staging instance into a target.
    mode "empty": the target database must hold no records; everything is copied.
    mode "replace": the target's audit trail and email log are kept as they are (never replaced)
    and the restore is added to the audit trail."""
    if mode not in ("empty", "replace"):
        raise BackupError("mode: empty veya replace")
    work = cfg.root / "tmp"
    tools = MongoTools(cfg.tools_dir, work)
    target = Source(target_uri, target_db)
    staged = Source(staging_uri, cfg.db_name)
    dump_dir = Path(tempfile.mkdtemp(prefix="apply-", dir=work))
    try:
        if mode == "empty" and target.digest()["collections"]:
            raise BackupError("Hedef veritabanı boş değil; 'replace' kipi gerekir.")
        tools.run("mongodump", staging_uri, [f"--db={cfg.db_name}", "--gzip", f"--out={dump_dir}"])
        args = ["--gzip", f"--dir={dump_dir}", "--drop", f"--nsInclude={cfg.db_name}.*"]
        if target_db != cfg.db_name:
            args += [f"--nsFrom={cfg.db_name}.*", f"--nsTo={target_db}.*"]
        keep = PRESERVE_ON_REPLACE if mode == "replace" else ()
        for name in keep:
            args.append(f"--nsExclude={cfg.db_name}.{name}")
        tools.run("mongorestore", target_uri, args)
        # Collections the backup did not have at that moment (created later) do not belong to it
        wanted = set(staged.db.list_collection_names())
        dropped = [n for n in target.db.list_collection_names()
                   if n not in wanted and n not in keep and not n.startswith("system.")]
        for name in dropped:
            target.db.drop_collection(name)
        check = compare_digests(staged.digest(exclude=keep), target.digest(exclude=keep))
        # Login sessions of the backup's time must not open again: everyone logs in anew
        sessions_ended = "sessions" in target.db.list_collection_names()
        if sessions_ended:
            target.db.drop_collection("sessions")
        entry = None
        if mode == "replace":
            entry = audit_chain.append_sync(target.db.audit_logs, audit_chain.new_entry(
                "backup", "backup-set", "restore", actor, (note or "yedek setinden geri yükleme")[:200]))
        return {"ok": check["ok"] is True, "digest": check, "mode": mode, "preserved": list(keep),
                "dropped_newer_collections": dropped, "sessions_ended": sessions_ended,
                "audit_seq": entry["seq"] if entry else None}
    finally:
        shutil.rmtree(dump_dir, ignore_errors=True)
        target.close()
        staged.close()


def drill(cfg: Config, chain: str | None = None, root: Path | None = None, photo_sample: int | None = 500) -> dict:
    """Restore test: the whole chain into a throw-away MongoDB, digest compared after every step;
    a random sample of vault photos is re-read (the weekly full re-reads all of them).
    Nothing outside the temporary folder is touched."""
    started = time.monotonic()
    staging, report = restore_to_staging(cfg, chain=chain, root=root)
    staging.stop()
    vault = Vault(Path(root or cfg.root)).verify(deep=True, sample=photo_sample)
    report["photos"] = vault
    report["ok"] = bool(report["ok"]) and not vault["damaged"] and not vault["missing"]
    report["seconds"] = round(time.monotonic() - started, 2)
    if root is None:
        save_state(cfg.root, last_drill={"at": iso(utcnow()), "chain": report["chain"], "ok": report["ok"],
                                         "steps": len(report["steps"]), "seconds": report["seconds"]})
    return report


# ---------------- NAS and offline copies ----------------

def sync_copy(root: Path, target: Path, deep: bool = False, label: str = "nas", allow_same_volume: bool = False) -> dict:
    """Copies the backup folder to a NAS folder or a removable disk: files the target lacks or has
    with another size (deep: another SHA-256). Every copied file is read back and its SHA-256
    compared. Nothing is deleted at the target. A target on the same drive as the backup folder
    is refused: it would not survive the loss of that disk (allow_same_volume: tests only)."""
    root, target = Path(root), Path(target)
    started = time.monotonic()
    anchor = target if target.exists() else target.parent
    if not anchor.exists():
        raise BackupError(f"Hedef klasöre ulaşılamıyor: {target}")
    if not chains(root):
        raise BackupError("Kopyalanacak yedek yok: önce bir tam yedek alınmalı.")
    if same_volume(root, target) and not allow_same_volume:
        raise BackupError(f"Hedef ({volume_of(target)}) yedek klasörüyle aynı diskte; harici kopya sayılmaz.")
    target.mkdir(parents=True, exist_ok=True)
    rep = {"target": str(target), "copied": 0, "bytes": 0, "already_there": 0, "failed": [], "source_problems": []}

    def put(src: Path, dst: Path, size: int, sha: str):
        if dst.is_file() and dst.stat().st_size == size and (not deep or sha256_file(dst) == sha):
            rep["already_there"] += 1
            return
        copy_hashed(src, dst)
        if sha256_file(dst) != sha:  # read back from the target
            rep["failed"].append(str(dst.relative_to(target)))
            return
        rep["copied"] += 1
        rep["bytes"] += size

    for chain in chains(root):
        steps = chain_steps(root, chain)
        bad = verify_steps(root, chain, steps, deep=deep)
        if bad:
            rep["source_problems"] += bad
            continue  # a damaged local set is not spread to the copies
        for m in steps:
            for f in m["files"]:
                put(root / "sets" / chain / f["path"], target / "sets" / chain / f["path"], f["size"], f["sha256"])
            name = "full.json" if m["kind"] == "full" else f"inc-{m['step']:04d}.json"
            mf = root / "sets" / chain / name
            put(mf, target / "sets" / chain / name, mf.stat().st_size, sha256_file(mf))
    vault = Vault(root)
    base = vault.dir.resolve()
    for p, row in vault.ledger().items():
        src, dst = safe_join(base, p), safe_join((target / "photos").resolve(), p)
        if src is None or dst is None:
            continue
        if not src.is_file():
            rep["source_problems"].append(f"kasada yok: {p}")
            continue
        put(src, dst, row["size"], row["sha256"])
    for name in ("photos.jsonl", "state.json"):
        f = root / name
        if f.is_file():
            data = f.read_bytes()  # written from this one read, so a change in between cannot mix
            dst = target / name
            if dst.is_file() and dst.read_bytes() == data:
                rep["already_there"] += 1
                continue
            tmp = dst.with_name(name + ".part")
            tmp.write_bytes(data)
            os.replace(tmp, dst)
            if dst.read_bytes() != data:
                rep["failed"].append(name)
            else:
                rep["copied"] += 1
                rep["bytes"] += len(data)
    rep["ok"] = not rep["failed"] and not rep["source_problems"]
    rep["seconds"] = round(time.monotonic() - started, 2)
    rep["capacity"] = capacity(target)
    rep["at"] = iso(utcnow())
    rep["disk"] = read_json(target / DISK_MARK) if (target / DISK_MARK).is_file() else None
    if label == "offline":
        (target / "OKUBENI.txt").write_text(
            "CCTV NEXUS çevrimdışı yedek kopyası.\n"
            f"Son kopyalama: {rep['at']}\n"
            "Doğrulamak için: python tools/backup_cli.py verify --root <bu klasör> --deep\n"
            "Bu diski kopyalama bitince bilgisayardan çıkarıp kilitli bir yerde saklayın.\n", encoding="utf-8")
    return rep


# ---------------- audit trail anchors ----------------

def check_audit_anchors(cfg: Config, root: Path | None = None) -> dict:
    """Compares the audit-trail anchors kept in the backups (and so on the NAS and offline disks)
    with the database. The hash chain alone shows a changed entry, but someone able to rewrite
    the whole chain could recompute every hash; the anchors outside the database would then no
    longer match. Read-only."""
    root = Path(root or cfg.root)
    anchors = []
    for chain in chains(root):
        for m in chain_steps(root, chain):
            a = m.get("audit_anchor") if not m.get("_unreadable") else None
            if a and "seq" in a:
                anchors.append({"chain": chain, "step": m.get("step"), "seq": a["seq"], "hash": a["hash"]})
    src = Source(cfg.mongo_uri, cfg.db_name)
    try:
        rows = list(src.db.audit_logs.find({"seq": {"$exists": True}}, {"_id": 0}).sort("seq", 1))
        legacy = src.db.audit_logs.count_documents({"seq": {"$exists": False}})
    finally:
        src.close()
    by_seq = {r["seq"]: r.get("hash") for r in rows}
    bad = [a for a in anchors if by_seq.get(a["seq"]) != a["hash"]]
    chain_check = audit_chain.verify_rows(rows, legacy)
    return {"ok": not bad and chain_check["ok"], "anchors": len(anchors), "mismatched": bad[:20],
            "mismatched_count": len(bad), "chain": chain_check}


# ---------------- status ----------------

def _age_h(at: str | None, now: datetime) -> float | None:
    try:
        return (now - datetime.fromisoformat(at)).total_seconds() / 3600
    except (TypeError, ValueError):
        return None


def state_checks(cfg: Config, st: dict, now: datetime) -> tuple[list[str], list[str]]:
    """(problems, notes) that can be told from the backup folder alone. Problems need someone to
    act: a failed or overdue backup, a failed copy, restore drill or audit check, a nearly full
    disk. Notes are setup reminders: no NAS yet, no offline copy yet."""
    problems, notes = [], []
    if not st.get("chain"):
        notes.append("Henüz tam yedek alınmadı.")
    last_run = st.get("last_run") or {}
    if last_run and not last_run.get("ok"):
        problems.append(f"Son yedekleme başarısız: {(st.get('last_error') or {}).get('message', '')[:200]}")
    ok_times = [r.get("at") for r in (st.get("last_full"), st.get("last_incremental")) if r and r.get("at")]
    newest = max(ok_times) if ok_times else None
    if st.get("chain") and ((_age_h(newest, now) or 999) > 26):
        problems.append("Son başarılı yedek 26 saatten eski: zamanlanmış görev çalışmamış olabilir.")
    sync = st.get("last_sync")
    off = st.get("last_offline")
    nas_fresh = bool(cfg.nas_dir and sync and sync.get("ok") and (_age_h(sync.get("at"), now) or 999) <= 26)
    off_fresh = bool(off and off.get("ok") and (_age_h(off.get("at"), now) or 999) <= 8 * 24)
    if st.get("chain") and not (nas_fresh or off_fresh):
        # A copy on the same computer protects against mistakes, not against losing the disk
        same = " ve canlı verilerle aynı birimde" if same_volume(cfg.root, cfg.storage_dir) else ""
        problems.append(f"Güncel harici kopya yok: yedekler yalnızca bu bilgisayarın diskinde ({volume_of(cfg.root)}{same}). "
                        "Disk arızası, kayıp veya fidye yazılımında yedekler de gider; NAS veya USB diske kopya alınana "
                        "kadar yedek güvende sayılmaz.")
    if cfg.nas_dir is None:
        if off_fresh or not st.get("chain"):  # otherwise the problem above already says it
            notes.append("NAS klasörü (BACKUP_MIRROR_DIR) ayarlı değil.")
    elif sync and not sync.get("ok"):
        problems.append(f"Son NAS kopyalaması başarısız: {(sync.get('error') or '')[:150]}")
    elif not sync:
        notes.append("NAS'a henüz kopya alınmadı.")
    elif (_age_h(sync.get("at"), now) or 999) > 26:
        problems.append("Son NAS kopyası 26 saatten eski.")
    if off and not off.get("ok"):
        problems.append("Son çevrimdışı disk kopyası başarısız.")
    elif nas_fresh and not off_fresh:
        notes.append("Çevrimdışı (çıkarılabilir disk) kopyası 8 günden eski veya hiç yapılmadı.")
    dr = st.get("last_drill")
    if dr and not dr.get("ok"):
        problems.append("Son geri yükleme tatbikatı başarısız.")
    elif st.get("chain") and (not dr or (_age_h(dr.get("at"), now) or 999) > 8 * 24):
        notes.append("Geri yükleme tatbikatı 8 günden eski veya hiç yapılmadı.")
    au = st.get("last_audit")
    if au and not au.get("ok"):
        problems.append("Denetim kaydı yedeklerdeki çapalarla tutmuyor: sonradan değiştirilmiş olabilir.")
    cap = capacity(cfg.root)
    if cap and cap.get("level") in ("warn", "critical"):
        problems.append(f"Yedek diski %{cap.get('used_pct')} dolu ({cap['level']}).")
    elif cap and cap.get("level") == "info":
        notes.append(f"Yedek diski %{cap.get('used_pct')} dolu.")
    return problems, notes


def summary(cfg: Config, now: datetime | None = None) -> dict:
    """What the application shows admins, read from the backup folder only (no database access,
    so it answers instantly even when the backup tool or MongoDB has trouble)."""
    st = load_state(cfg.root)
    if not st:
        return {"configured": False}
    problems, notes = state_checks(cfg, st, now or utcnow())
    keep = ("chain", "step", "last_ts_iso", "last_full", "last_incremental", "last_run", "last_error", "last_sync",
            "last_offline", "offline_disks", "last_drill", "last_audit")
    return {"configured": True, "root": str(cfg.root), **{k: st.get(k) for k in keep},
            "problems": problems, "notes": notes, "capacity": capacity(cfg.root)}


def status(cfg: Config, now: datetime | None = None) -> dict:
    now = now or utcnow()
    st = load_state(cfg.root)
    problems, notes = state_checks(cfg, st, now)
    out = {"root": str(cfg.root), "state": st, "capacity": {"local": capacity(cfg.root), "nas": capacity(cfg.nas_dir)}}
    try:
        src = Source(cfg.mongo_uri, cfg.db_name, timeout_ms=5000)
        try:
            oldest, newest = src.oplog_bounds()
            out["oplog"] = {"oldest_iso": ts_iso(oldest), "newest_iso": ts_iso(newest),
                            "window_hours": round((newest.time - oldest.time) / 3600, 1)}
            if st.get("last_ts") and oldest > ts_from(st["last_ts"]):
                notes.append("Oplog zincir noktasını artık içermiyor: sonraki yedek kendiliğinden tam olacak.")
        finally:
            src.close()
    except PyMongoError as e:
        problems.append(f"Veritabanına bağlanılamadı: {mask_uri(str(e))[:150]}")
    nas = out["capacity"]["nas"]
    if nas and nas.get("error"):
        problems.append(f"NAS klasörüne ulaşılamıyor: {nas['path']}")
    elif nas and nas.get("level") in ("warn", "critical"):
        problems.append(f"NAS diski %{nas.get('used_pct')} dolu ({nas['level']}).")
    out["problems"], out["notes"], out["warnings"] = problems, notes, problems + notes
    return out
