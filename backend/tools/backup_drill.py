"""Backup drill: proves the weekly full + daily incremental backups end to end.

Runs on throw-away MongoDB instances and folders only. The live database is at most READ once,
to copy its data into the drill (--seed live, a read-only mongodump); nothing is written there.

  1. a source MongoDB, set up like production (replica set, oplog 5 GB / 168 h), is filled with a
     copy of the live data (--seed live) or the 3-year test data (--seed scale);
  2. the application itself runs against it and a scripted workload uses its API the way people
     do: CCTV logs, incidents with real JPEG photos, cash counts edited live, tip counts, rosters,
     player visits, blacklist, dealer evaluations, users, an in-app backup and an in-app restore;
  3. a full backup while writes continue, then one incremental per simulated day (also during writes);
  4. every step of the chain is restored into a staging MongoDB and its digest compared;
  5. point-in-time restore to just before a deletion; photos restored and checked by SHA-256;
  6. failure cases: a damaged and a missing backup file, an oplog gap, a damaged vault photo, a
     damaged NAS copy, an unreachable NAS, restores into an existing (audit trail kept) and an
     empty database, an offline-disk copy;
  7. --auth: the same with MongoDB authentication and least-privilege users (tools/mongo_auth_setup.py).

    python tools/backup_drill.py --seed live  [--auth] [--days 3] [--photos-per-day 50] [--out report.json]
    python tools/backup_drill.py --seed scale --scale-storage <folder of the scale test photos>
"""
import argparse
import base64
import json
import os
import random
import secrets
import shutil
import string
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import uuid
from datetime import date, datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from zoneinfo import ZoneInfo

import bcrypt
import requests
from bson.timestamp import Timestamp
from dotenv import dotenv_values
from PIL import Image
from pymongo import MongoClient
from pymongo.errors import AutoReconnect, ConnectionFailure, OperationFailure

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "tools"))

import audit_chain  # noqa: E402
import backup_sets as bs  # noqa: E402
import mongo_auth_setup as auth  # noqa: E402

DB = "cctv_nexus"
EXE = ".exe" if os.name == "nt" else ""
MONGOD = Path(os.environ.get("MONGOD_PATH") or REPO / ".local" / "mongodb" / "bin" / f"mongod{EXE}")
TOOLS = Path(os.environ.get("MONGO_TOOLS_DIR") or REPO / ".local" / "mongodb-tools" / "bin")
RESULTS: list = []
MEASURES: dict = {}


def say(msg):
    print(msg, flush=True)


def record(code, ok, detail):
    RESULTS.append({"check": code, "result": "PASS" if ok else "FAIL", "detail": detail})
    say(f"[{'PASS' if ok else 'FAIL'}] {code}: {detail}")


def mb(n):
    return round(n / 1024 / 1024, 2)


# ---------------- instances ----------------

class SourceMongod:
    """Like the production server: single-node replica set, 5 GB oplog kept at least 168 h."""

    def __init__(self, root: Path, keyfile: Path | None):
        self.port = bs.free_port()
        self.dir = root / "src-db"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.args = [str(MONGOD), "--dbpath", str(self.dir), "--port", str(self.port), "--bind_ip", "127.0.0.1",
                     "--replSet", "rs-drill", "--oplogSize", "5120", "--oplogMinRetentionHours", "168",
                     "--wiredTigerCacheSizeGB", "0.5"]
        if keyfile:
            self.args += ["--keyFile", str(keyfile)]  # turns authentication on
        self.log = root / "src-mongod.log"
        self.proc = None

    @property
    def base_uri(self):
        return f"mongodb://127.0.0.1:{self.port}/?replicaSet=rs-drill"

    def start(self):
        self.proc = subprocess.Popen(self.args, stdout=open(self.log, "ab"), stderr=subprocess.STDOUT)
        c = MongoClient(f"mongodb://127.0.0.1:{self.port}/?directConnection=true", serverSelectionTimeoutMS=2000)
        deadline = time.time() + 90
        while True:
            try:
                c.admin.command("ping")
                break
            except (ConnectionFailure, OperationFailure):
                if time.time() > deadline:
                    raise
                time.sleep(0.5)
        try:
            c.admin.command("replSetInitiate", {"_id": "rs-drill", "members": [{"_id": 0, "host": f"127.0.0.1:{self.port}"}]})
        except OperationFailure as e:
            if e.code != 23:
                raise
        while not c.admin.command("hello").get("isWritablePrimary"):
            time.sleep(0.3)
        c.close()
        return self

    def stop(self, admin_uri):
        try:
            MongoClient(admin_uri, serverSelectionTimeoutMS=5000).admin.command("shutdown", force=True)
        except (AutoReconnect, ConnectionFailure, OperationFailure):
            pass
        if self.proc:
            try:
                self.proc.wait(timeout=60)
            except subprocess.TimeoutExpired:
                self.proc.kill()


class AppServer:
    def __init__(self, work: Path, uri: str, storage: Path):
        self.port = bs.free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        env = dict(os.environ)
        env.update(MONGO_URL=uri, DB_NAME=DB, STORAGE_DIR=str(storage), HOST="127.0.0.1", PORT=str(self.port),
                   JWT_SECRET=secrets.token_urlsafe(48), ADMIN_USERNAME="admin",
                   ADMIN_PASSWORD=secrets.token_urlsafe(12) + "7b", LOG_LEVEL="warning", BACKUP_MIRROR_DIR="",
                   RESEND_API_KEY="", SSL_CERTFILE="", SSL_KEYFILE="")
        self.env = env
        self.out = open(work / "app.log", "ab")

    def start(self):
        self.proc = subprocess.Popen([sys.executable, str(BACKEND / "run.py")], cwd=str(BACKEND), env=self.env,
                                     stdout=self.out, stderr=subprocess.STDOUT)
        deadline = time.time() + 90
        while True:
            try:
                if requests.get(f"{self.base}/api/auth/me", timeout=2).status_code == 401:
                    return self
            except requests.RequestException:
                pass
            if self.proc.poll() is not None or time.time() > deadline:
                raise RuntimeError("application did not start (see app.log)")
            time.sleep(0.5)

    def stop(self):
        self.proc.terminate()
        try:
            self.proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        self.out.close()  # otherwise the work folder cannot be removed on Windows


class Api:
    def __init__(self, base, user, password):
        self.base = base
        self.s = requests.Session()
        r = self.s.post(f"{base}/api/auth/login", json={"username": user, "password": password}, timeout=30)
        r.raise_for_status()
        self.token = r.json()["token"]
        self.s.headers["Authorization"] = f"Bearer {self.token}"
        self.calls = 0

    def _do(self, method, path, **kw):
        r = self.s.request(method, f"{self.base}{path}", timeout=120, **kw)
        self.calls += 1
        if r.status_code >= 400:
            raise RuntimeError(f"{method} {path} -> {r.status_code}: {r.text[:300]}")
        return r.json() if r.content and r.headers.get("content-type", "").startswith("application/json") else r

    def get(self, p, **kw):
        return self._do("GET", p, **kw)

    def post(self, p, **kw):
        return self._do("POST", p, **kw)

    def put(self, p, **kw):
        return self._do("PUT", p, **kw)

    def delete(self, p, **kw):
        return self._do("DELETE", p, **kw)

    def upload(self, data: bytes, name: str):
        return self.post("/api/uploads", files={"file": (name, data, "image/jpeg")})["id"]


class Writer(threading.Thread):
    """Keeps writing CCTV logs through the API while a backup runs."""

    def __init__(self, base, token):
        super().__init__(daemon=True)
        self.s = requests.Session()
        self.s.headers["Authorization"] = f"Bearer {token}"
        self.base, self.count, self.errors = base, 0, 0
        self.stop_ev = threading.Event()

    def run(self):
        while not self.stop_ev.is_set():
            try:
                r = self.s.post(f"{self.base}/api/logs", json={"date": date.today().isoformat(), "time": "12:00", "shift": "Day",
                                                               "message": f"yedek sırasında yazıldı {self.count}", "category": "casino"}, timeout=30)
                self.count += r.status_code < 400
                self.errors += r.status_code >= 400
            except requests.RequestException:
                self.errors += 1
            time.sleep(0.03)

    def finish(self):
        self.stop_ev.set()
        self.join()
        return self.count


def jpeg(rng: random.Random) -> bytes:
    """A real JPEG photo (smooth random content, 1600x1200, ~0.2-0.5 MB)."""
    small = Image.frombytes("RGB", (160, 120), rng.randbytes(160 * 120 * 3))
    img = small.resize((1600, 1200), Image.BICUBIC)
    buf = BytesIO()
    img.save(buf, "JPEG", quality=88)
    return buf.getvalue()


# ---------------- data ----------------

def seed(args, tools, admin_uri, work, storage):
    out = work / "seed"
    if args.seed == "live":
        live = dotenv_values(BACKEND / ".env")
        live_db = live["DB_NAME"]
        # READ-ONLY copy of the live database into the drill instance (mongodump only reads)
        tools.run("mongodump", live["MONGO_URL"], [f"--db={live_db}", "--gzip", f"--out={out}"])
        tools.run("mongorestore", admin_uri, ["--gzip", f"--dir={out}", f"--nsInclude={live_db}.*",
                                              f"--nsFrom={live_db}.*", f"--nsTo={DB}.*"])
        live_storage = Path(live.get("STORAGE_DIR") or BACKEND / "storage")
        uploads = live_storage / "cctv-nexus" / "uploads"
        if uploads.is_dir():
            shutil.copytree(uploads, storage / "cctv-nexus" / "uploads", dirs_exist_ok=True)
    elif args.seed == "scale":
        tools.run("mongodump", args.scale_uri, [f"--db={args.scale_db}", "--gzip", f"--out={out}"])
        tools.run("mongorestore", admin_uri, ["--gzip", f"--dir={out}", f"--nsInclude={args.scale_db}.*",
                                              f"--nsFrom={args.scale_db}.*", f"--nsTo={DB}.*"])
        shutil.copytree(args.scale_storage, storage, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("backups", "tmp"))
    shutil.rmtree(out, ignore_errors=True)  # the copy now lives only in the drill instance


def prepare(admin_uri) -> str:
    """A drill user (the copy's real users keep their passwords) and the in-app daily backup kept
    out of the way (it would otherwise write at an unplanned moment)."""
    c = MongoClient(admin_uri)
    db = c[DB]
    pw = secrets.token_urlsafe(16) + "9a"
    db.users.delete_many({"username": "drill_admin"})
    db.users.insert_one({"id": str(uuid.uuid4()), "username": "drill_admin", "name": "Tatbikat", "role": "admin",
                         "password_hash": bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode(),
                         "created_at": datetime.now(timezone.utc).isoformat()})
    s = db.settings.find_one({"_id": "backup"}) or {}
    today = datetime.now(ZoneInfo(s.get("timezone") or "Europe/Nicosia")).strftime("%Y-%m-%d")
    db.settings.update_one({"_id": "backup"}, {"$set": {"last_daily": today}}, upsert=True)
    c.close()
    return pw


def workload(api: Api, day: int, rng: random.Random, photos: int, ctx: dict) -> dict:
    d = (date.today() - timedelta(days=4 - day)).isoformat()
    month = d[:7]
    t0 = time.monotonic()
    logs = [api.post("/api/logs", json={"date": d, "time": f"{8 + i % 12:02d}:{i % 60:02d}", "shift": "Day",
                                         "location": "Pit 1", "priority": "Normal", "category": "casino",
                                         "message": f"Tatbikat kaydı gün {day} #{i}"})["id"] for i in range(40)]
    for lid in logs[:5]:
        api.put(f"/api/logs/{lid}", json={"date": d, "time": "09:00", "shift": "Day", "location": "Pit 1",
                                          "category": "casino", "message": "düzeltildi"})
    for lid in logs[-3:]:
        api.delete(f"/api/logs/{lid}")
    per = max(1, photos // 10)
    for k in range(10):
        ids = [api.upload(jpeg(rng), f"IMG_{day}{k}{j}.jpg") for j in range(per)]
        inc = api.post("/api/incidents", json={"location": "Pit 2", "date": d, "time": "21:30", "subject": f"Tatbikat {day}-{k}",
                                               "value": 100 + k, "explanation": "Tatbikat açıklaması", "images": ids})
        ctx["incidents"].append(inc["id"])
    first = ctx["incidents"][-10]
    api.put(f"/api/incidents/{first}", json={"location": "Pit 3", "date": d, "time": "22:00", "subject": f"Tatbikat {day} güncellendi",
                                             "value": 999, "explanation": "güncellendi",
                                             "images": api.get(f"/api/incidents/{first}")["images"]})
    tables = [{"game_code": "AR" if t % 2 else "BJ", "table_no": t, "float_qty": {"25": 10, "100": 5}, "close": {}} for t in range(1, 41)]
    cc = api.post("/api/cashcounts", json={"date": d, "tables": tables, "notes": ""})
    for e in range(60):  # live editing: every change saved
        tables[e % 40]["close"] = {"25": e, "100": e % 7}
        api.put(f"/api/cashcounts/{cc['id']}", json={"date": d, "tables": tables, "notes": f"düzenleme {e}",
                                                     "rates": {"try": 35.5, "eur": 0.92, "gbp": 0.79}})
    ctx["cash"].append(cc["id"])
    items = [{"name": f"Masa {i}", "usd": 0, "eur": 0, "try": 0, "gbp": 0} for i in range(30)]
    tc = api.post("/api/tipcounts", json={"date": d, "items": items})
    for e in range(10):
        items[e]["usd"] = 10 * e
        api.put(f"/api/tipcounts/{tc['id']}", json={"date": d, "items": items})
    roster = api.get(f"/api/manager-shifts/{month}")
    name = f"TATBIKAT YONETICI {day}"
    if not any(m["name"] == name for m in roster.get("managers") or []):
        api.post(f"/api/manager-shifts/{month}/managers", json={"name": name})
        roster = api.get(f"/api/manager-shifts/{month}")
    mid = next(m["id"] for m in roster["managers"] if m["name"] == name)
    for n in range(1, 11):
        api.put(f"/api/manager-shifts/{month}/cell", json={"manager_id": mid, "day": n, "time_in": "20:00", "time_out": "04:00"})
    api.put(f"/api/visitors/{d}", json={"count": 100 + day})
    bl = api.post("/api/blacklist", json={"location": "Giriş", "date": d, "subject": "Tatbikat", "explanation": "deneme",
                                          "guests": [{"name": "Deneme Misafir", "guest_id": f"G{day}"}]})
    api.put(f"/api/blacklist/{bl['id']}", json={"location": "Giriş", "date": d, "subject": "Tatbikat (güncellendi)",
                                                "explanation": "deneme", "guests": [{"name": "Deneme Misafir", "guest_id": f"G{day}"}]})
    for e in range(3):
        api.post("/api/dealer-evals", json={"date": d, "dealer": "Deneme Krupiye", "evaluator": "Deneme", "notes": "", "games": {}})
    return {"day": day, "seconds": round(time.monotonic() - t0, 1), "photos": per * 10}


def step_detail(m):
    ph = m["photos"]
    extra = (f"{m['entries']} oplog kaydı ({m['operations']} işlem, {m['batched_entries']} toplu)" if m["kind"] == "incremental"
             else f"dump {m['dump_seconds']} sn")
    return (f"{extra}; {mb(m['size'])} MB; {m['seconds']} sn (özet {m['digest_seconds']} sn, fotoğraf {m['photo_seconds']} sn); "
            f"fotoğraf {ph['copied']} yeni / {ph['already_in_vault']} kasada / {ph['missing_on_server']} eksik / "
            f"{ph['changed_since_upload_count']} değişmiş")


def flip_byte(path: Path, at: int | None = None):
    data = bytearray(path.read_bytes())
    i = len(data) // 2 if at is None else at
    data[i] ^= 0xFF
    path.write_bytes(bytes(data))


def missing_drive() -> Path:
    for letter in reversed(string.ascii_uppercase[3:]):
        if not Path(f"{letter}:\\").exists():
            return Path(f"{letter}:\\cctv-nas\\yedek")
    return Path(r"\\127.0.0.1\cctv-no-such-share\yedek")


# ---------------- the drill ----------------

def run(args, work: Path):
    tools = bs.MongoTools(TOOLS, work / "tmp")
    keyfile = None
    if args.auth:
        keyfile = work / "keyfile"
        keyfile.write_text(base64.b64encode(os.urandom(48)).decode())
        try:
            os.chmod(keyfile, 0o600)
        except OSError:
            pass
    src = SourceMongod(work, keyfile).start()
    say(f"source MongoDB on port {src.port} (auth: {bool(args.auth)})")
    if args.auth:
        envp = auth.create(src.base_uri, DB, work / "secrets")
        env = auth.read_env(envp)
        admin_uri, app_uri, backup_uri, restore_uri = (env[k] for k in ("MONGO_ADMIN_URL", "MONGO_URL", "BACKUP_MONGO_URL", "RESTORE_MONGO_URL"))
    else:
        envp = None
        admin_uri = app_uri = backup_uri = restore_uri = src.base_uri
    app = None
    try:
        storage = work / "storage"
        storage.mkdir(parents=True, exist_ok=True)
        t = time.monotonic()
        seed(args, tools, admin_uri, work, storage)
        MEASURES["seed_seconds"] = round(time.monotonic() - t, 1)
        counts = {n: MongoClient(admin_uri)[DB][n].count_documents({}) for n in MongoClient(admin_uri)[DB].list_collection_names()}
        MEASURES["seed_counts"] = counts
        say(f"seeded ({args.seed}): {sum(counts.values())} records in {len(counts)} collections")
        pw = prepare(admin_uri)
        app = AppServer(work, app_uri, storage).start()
        api = Api(app.base, "drill_admin", pw)
        source = bs.Source(backup_uri, DB)
        cfg = bs.Config(backup_uri, DB, storage, work / "backup-root", TOOLS, MONGOD, nas_dir=work / "nas")
        rng = random.Random(20261110)
        ctx = {"incidents": [], "cash": []}
        MEASURES["workload"] = [workload(api, 0, rng, args.photos_per_day, ctx)]

        w = Writer(app.base, api.token)
        w.start()
        full = bs.run_full(cfg, "tatbikat")
        written = w.finish()
        record("B1 tam yedek (yazma sürerken)", full["digest"] is not None and full["photos"]["missing_on_server"] == 0
               and full["vault_check"]["damaged"] == 0, f"yedek sırasında {written} kayıt yazıldı; " + step_detail(full))
        MEASURES["full"] = {k: full[k] for k in ("size", "seconds", "dump_seconds", "digest_seconds", "photo_seconds")}
        MEASURES["incrementals"] = []

        marker = None
        for day in range(1, args.days + 1):
            MEASURES["workload"].append(workload(api, day, rng, args.photos_per_day, ctx))
            if day == 2:
                b = api.post("/api/backups")
                for i in range(5):
                    api.post("/api/logs", json={"date": date.today().isoformat(), "message": f"geri alınacak {i}", "category": "casino"})
                r = api.post(f"/api/backups/{b['id']}/restore")
                record("A1 uygulama içi yedek + geri yükleme (toplu silme/yazma)", r["verification"]["ok"],
                       f"uygulamanın kendi geri yüklemesi doğrulandı: {r['verification']}")
                time.sleep(1.5)
                marker_ts = source.snapshot_time()
                marker = {"wall": bs.utcnow(), "digest": source.digest(marker_ts), "victim": ctx["incidents"][0]}
                time.sleep(1.5)
                api.delete(f"/api/incidents/{marker['victim']}")
                api.delete(f"/api/cashcounts/{ctx['cash'][0]}")
            if day == 3:
                api.post("/api/auth/register", json={"username": "tatbikat_op", "password": secrets.token_urlsafe(10) + "4k",
                                                     "name": "Tatbikat Operatör", "role": "user"})
                users = api.get("/api/auth/users")
                uid = next(u["id"] for u in users if u["username"] == "tatbikat_op")
                api.put(f"/api/auth/users/{uid}/password", json={"new_password": secrets.token_urlsafe(10) + "7m"})
                MongoClient(admin_uri)[DB].logs.create_index("priority")  # as a new program version would
            w = Writer(app.base, api.token)
            w.start()
            inc = bs.run_incremental(cfg)
            written = w.finish()
            record(f"B2 artımlı yedek gün {day} (yazma sürerken)", inc["digest"] is not None and inc["photos"]["missing_on_server"] == 0,
                   f"yedek sırasında {written} kayıt yazıldı; " + step_detail(inc))
            MEASURES["incrementals"].append({k: inc[k] for k in ("entries", "operations", "batched_entries", "size", "seconds", "digest_seconds")})

        # ---- checks on the finished chain
        rep = bs.verify_root(cfg.root, deep=True, deep_photos=True)
        record("C1 yerel yedek doğrulaması (SHA-256, zincir, fotoğraflar)", rep["ok"],
               f"{len(rep['chains'])} zincir; fotoğraf {rep['photos']['ok']}/{rep['photos']['files']} sağlam")
        t = time.monotonic()
        dr = bs.drill(cfg)
        steps = [f"{s['step']}:{'aynı' if s['digest']['ok'] and s['layout']['ok'] else 'FARKLI'}" for s in dr["steps"]]
        auth_check = dr["steps"][0].get("auth") or {}
        record("C2 zincirin her adımı geçici MongoDB'ye geri yüklendi: kayıtlar, koleksiyonlar (boşlar dahil), indeksler"
               + (", veritabanı kullanıcıları" if auth_check.get("users") else ""), dr["ok"],
               f"adımlar {', '.join(steps)}; koleksiyon {dr['steps'][0]['layout'].get('collections')}; "
               f"kullanıcı {auth_check.get('users', 0)}; {round(time.monotonic() - t, 1)} sn")
        MEASURES["drill_seconds"] = round(time.monotonic() - t, 1)
        if not dr["ok"]:
            for s in dr["steps"]:
                for k in ("digest", "layout"):
                    if s[k].get("differences"):
                        say(json.dumps(s[k]["differences"], indent=1, default=str)[:3000])

        staging, _ = bs.restore_to_staging(cfg)
        try:
            same_idx = bs.Source(staging.uri, DB).indexes() == source.indexes()
            record("C3 dizinler (index) kaynakla aynı (sonradan eklenen dizin dahil)", same_idx, "")
        finally:
            staging.stop()

        t = time.monotonic()
        staging, prep = bs.restore_to_staging(cfg, until=marker["wall"])
        try:
            pit = bs.Source(staging.uri, DB)
            got = pit.digest()
            same = bs.compare_digests(marker["digest"], got)
            victim_back = pit.db.incidents.count_documents({"id": marker["victim"]}) == 1
            record("C4 belirli ana dönüş (silmeden 1,5 sn öncesi)", same["ok"] and victim_back,
                   f"o anki içerik özetiyle aynı: {same['ok']}; silinen olay geri geldi: {victim_back}; {round(time.monotonic() - t, 1)} sn")
        finally:
            staging.stop()

        t = time.monotonic()
        files = list(MongoClient(admin_uri)[DB].files.find({}, {"_id": 0, "storage_path": 1, "thumb_path": 1, "sha256": 1}))
        paths = [p for f in files for p in (f.get("storage_path"), f.get("thumb_path")) if p]
        restored = work / "restored-storage"
        pr = bs.Vault(cfg.root).restore_to(restored, paths)
        wrong = sum(1 for f in files if f.get("sha256") and bs.sha256_file(restored / f["storage_path"]) != f["sha256"])
        with_sha = sum(1 for f in files if f.get("sha256"))
        record("C5 fotoğraflar kasadan geri yüklendi, SHA-256 yüklemedeki değerle aynı",
               pr["bad_copies"] == 0 and pr["not_in_vault"] == 0 and wrong == 0,
               f"{pr['copied']} dosya; kayıtlı SHA-256'sı olan {with_sha} fotoğrafın {with_sha - wrong} tanesi birebir aynı; "
               f"{round(time.monotonic() - t, 1)} sn")
        MEASURES["vault"] = {"files": len(bs.Vault(cfg.root).ledger()),
                             "mb": mb(sum(r["size"] for r in bs.Vault(cfg.root).ledger().values()))}

        chain = bs.chains(cfg.root)[-1]
        target = cfg.root / "sets" / chain / "inc-0002" / "local" / "oplog.rs.bson.gz"
        original = target.read_bytes()
        flip_byte(target)
        bad = bs.verify_root(cfg.root)
        try:
            bs.restore_to_staging(cfg)
            refused = False
        except bs.BackupError:
            refused = True
        target.write_bytes(original)
        record("D1 bozulmuş artımlı dosya fark edilir, geri yükleme reddedilir", not bad["ok"] and refused and bs.verify_root(cfg.root)["ok"],
               f"bulunan: {bad['problems'][:1]}; geri yükleme reddedildi: {refused}")

        mf = cfg.root / "sets" / chain / "inc-0002.json"
        mf.rename(mf.with_suffix(".bak"))
        bad = bs.verify_root(cfg.root)
        try:
            bs.restore_to_staging(cfg)
            refused = False
        except bs.BackupError:
            refused = True
        mf.with_suffix(".bak").rename(mf)
        record("D2 eksik artımlı yedek (zincir boşluğu) fark edilir, geri yükleme reddedilir", not bad["ok"] and refused,
               f"bulunan: {bad['problems'][:1]}")

        photo = next(iter(bs.Vault(cfg.root).ledger()))
        vfile = cfg.root / "photos" / photo
        flip_byte(vfile)
        found = bs.Vault(cfg.root).verify(deep=True, storage_dir=storage, heal=True)
        record("D3 kasada bozulan fotoğraf bulunur ve sunucudaki sağlam kopyadan onarılır",
               found["damaged"] == 1 and found["healed"] == 1 and bs.Vault(cfg.root).verify(deep=True)["damaged"] == 0,
               f"bozuk {found['damaged']}, onarılan {found['healed']}")

        nas = cfg.nas_dir
        # the drill has one disk: its "NAS" and "USB disk" are folders on it (allowed for tests only)
        try:
            bs.sync_copy(cfg.root, nas)
            refused = False
        except bs.BackupError:
            refused = True
        record("E0 aynı diskteki hedef harici kopya sayılmaz, kopyalama reddedilir", refused, str(nas))
        t = time.monotonic()
        s1 = bs.sync_copy(cfg.root, nas, allow_same_volume=True)
        v1 = bs.verify_root(nas, deep=True, deep_photos=True)
        record("E1 NAS kopyası (her dosya geri okunup SHA-256 karşılaştırıldı)", s1["ok"] and v1["ok"],
               f"{s1['copied']} dosya, {mb(s1['bytes'])} MB, {s1['seconds']} sn")
        MEASURES["nas_first_copy"] = {"files": s1["copied"], "mb": mb(s1["bytes"]), "seconds": s1["seconds"]}
        nas_file = nas / "sets" / chain / "full.json"
        flip_byte(nas_file, at=10)
        bad = bs.verify_root(nas)
        s2 = bs.sync_copy(cfg.root, nas, deep=True, allow_same_volume=True)
        record("E2 NAS'ta bozulan dosya fark edilir, derin eşitleme onarır",
               not bad["ok"] and s2["copied"] >= 1 and bs.verify_root(nas, deep=True, deep_photos=True)["ok"],
               f"bulunan: {bad['problems'][:1]}; onarılan dosya: {s2['copied']}")
        unreachable = missing_drive()
        try:
            bs.sync_copy(cfg.root, unreachable, allow_same_volume=True)
            raised = False
        except bs.BackupError:
            raised = True
        record("E3 NAS'a ulaşılamazsa hata verilir, yerel yedek etkilenmez", raised and bs.verify_root(cfg.root)["ok"], str(unreachable))
        usb = work / "usb" / "CCTV-YEDEK"
        usb.parent.mkdir(parents=True)
        prep = bs.check_target(cfg, usb, prepare=True, label="CCTV-YEDEK-1")
        record("E5 harici disk hazırlık kontrolü: aynı diskteki klasör UYGUN DEĞİL bulunur, disk kimliği yazılır",
               not prep["ok"] and any(c["check"] == "ayrı birim" and not c["ok"] for c in prep["checks"]) and prep["disk"],
               "; ".join(f"{c['check']}={'tamam' if c['ok'] else 'HATA'}" for c in prep["checks"]))
        s3 = bs.sync_copy(cfg.root, usb, deep=True, label="offline", allow_same_volume=True)
        record("E4 çevrimdışı disk kopyası", s3["ok"] and bs.verify_root(usb, deep=True, deep_photos=True)["ok"]
               and (usb / "OKUBENI.txt").exists() and (s3.get("disk") or {}).get("id") == prep["disk"]["id"],
               f"{s3['copied']} dosya, {mb(s3['bytes'])} MB, {s3['seconds']} sn; disk kimliği kayda geçti: {(s3.get('disk') or {}).get('label')}")

        # restore into an existing database: its audit trail is kept and the restore is added to it
        admin = MongoClient(admin_uri)
        tools.run("mongodump", admin_uri, [f"--db={DB}", "--gzip", f"--out={work / 'copy'}"])
        tools.run("mongorestore", admin_uri, ["--gzip", f"--dir={work / 'copy'}", f"--nsInclude={DB}.*",
                                              f"--nsFrom={DB}.*", f"--nsTo={DB}_target.*"])
        shutil.rmtree(work / "copy")
        tgt = admin[f"{DB}_target"]
        last = tgt.audit_logs.find_one({"seq": {"$exists": True}}, {"_id": 0, "seq": 1, "hash": 1}, sort=[("seq", -1)])
        tgt.audit_logs.insert_one(audit_chain.chain(audit_chain.new_entry("log", "x", "create", "tatbikat", "geri yüklemeden sonra kalmalı"), last))
        tgt.extra_newer.insert_one({"note": "yedekten sonra oluşmuş tablo"})
        audit_before = tgt.audit_logs.count_documents({})
        if args.auth:
            admin.admin.command("grantRolesToUser", "cctv_restore", roles=[{"role": "read", "db": f"{DB}_target"},
                                                                            {"role": "read", "db": f"{DB}_empty"}])
        staging, _ = bs.restore_to_staging(cfg)
        try:
            ap = bs.apply_to_target(cfg, staging.uri, restore_uri, f"{DB}_target", "replace", "tatbikat", "tatbikat geri yüklemesi")
            rows = list(tgt.audit_logs.find({"seq": {"$exists": True}}, {"_id": 0}).sort("seq", 1))
            chain_ok = audit_chain.verify_rows(rows)["ok"]
            record("F1 mevcut veritabanına geri yükleme: denetim kaydı korunur, geri yükleme kayda eklenir",
                   ap["ok"] and tgt.audit_logs.count_documents({}) == audit_before + 1 and chain_ok
                   and "extra_newer" in ap["dropped_newer_collections"],
                   f"içerik aynı: {ap['ok']}; denetim kaydı {audit_before} -> {tgt.audit_logs.count_documents({})}, zincir geçerli: {chain_ok}; "
                   f"yedekten sonra oluşan tablo kaldırıldı: {ap['dropped_newer_collections']}")
            ae = bs.apply_to_target(cfg, staging.uri, restore_uri, f"{DB}_empty", "empty", "tatbikat")
            record("F2 boş veritabanına (yeni sunucu) tam geri yükleme", ae["ok"], f"denetim kaydı dahil içerik aynı: {ae['ok']}")
        finally:
            staging.stop()

        bs.save_state(cfg.root, last_ts={"t": 1, "i": 1})
        g = bs.run_scheduled(cfg)
        record("D4 oplog boşluğu: artımlı yerine kendiliğinden tam yedek alınır", g["kind"] == "full" and "oplog" in g.get("reason", ""),
               f"neden: {g.get('reason')}")
        dr2 = bs.drill(cfg)
        record("D5 yeni zincirin tatbikatı", dr2["ok"], f"{len(dr2['steps'])} adım")

        # ---- the command-line tool itself, as the scheduled task and IT would run it
        cli_env = dict(os.environ)
        cli_env.update(MONGO_URL=backup_uri, BACKUP_MONGO_URL=backup_uri, DB_NAME=DB, STORAGE_DIR=str(storage),
                       BACKUP_SETS_DIR=str(work / "cli-root"), BACKUP_MIRROR_DIR=str(work / "cli-nas"),
                       MONGO_TOOLS_DIR=str(TOOLS), MONGOD_PATH=str(MONGOD),
                       BACKUP_ALERTS="off",  # the drill must not write to this computer's event log
                       BACKUP_ALLOW_SAME_VOLUME="1")  # its "NAS" and "USB" are folders on the same disk

        def cli(*argv):
            p = subprocess.run([sys.executable, str(BACKEND / "tools" / "backup_cli.py"), *argv], env=cli_env,
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1800)
            return p.returncode, (p.stdout + p.stderr).strip()

        rc1, out1 = cli("run")
        api.post("/api/logs", json={"date": date.today().isoformat(), "message": "komut satırı testi", "category": "casino"})
        time.sleep(1.5)
        cli_marker = bs.utcnow()
        time.sleep(1.5)
        victim = ctx["incidents"][1]
        api.delete(f"/api/incidents/{victim}")
        rc2, out2 = cli("run")
        rc3, out3 = cli("offline", "--to", str(work / "cli-usb"))
        rc4, out4 = cli("verify", "--root", str(work / "cli-nas"), "--deep-photos")
        rc5, out5 = cli("audit")
        rc6, out6 = cli("--json", "status")
        warnings = json.loads(out6).get("warnings", []) if rc6 == 0 else ["status okunamadı"]
        if args.auth:
            admin.admin.command("grantRolesToUser", "cctv_restore", roles=[{"role": "read", "db": f"{DB}_cli"}])
        rc7, out7 = cli("restore", "--until", cli_marker.isoformat(), "--to-uri", restore_uri, "--to-db", f"{DB}_cli",
                        "--mode", "empty", "--yes")
        back = admin[f"{DB}_cli"].incidents.count_documents({"id": victim}) == 1
        record("H1 komut satırı aracı: run (tam) / run (artımlı) / offline / verify / audit / status / restore",
               [rc1, rc2, rc3, rc4, rc5, rc6, rc7] == [0, 0, 0, 0, 0, 0, 0] and "tam yedek" in out1 and "artımlı yedek" in out2 and back,
               f"çıkış kodları {[rc1, rc2, rc3, rc4, rc5, rc6, rc7]}; silinen olay ana dönüşle geri geldi: {back}; "
               f"kalan uyarılar: {warnings}")
        for rc, out in ((rc1, out1), (rc2, out2), (rc3, out3), (rc4, out4), (rc5, out5), (rc7, out7)):
            if rc:
                say(out[-1500:])
        for i in range(3):
            api.post("/api/logs", json={"date": date.today().isoformat(), "message": f"eşik testi {i}", "category": "casino"})
        cli_env["BACKUP_MAX_INCREMENTAL_ENTRIES"] = "2"
        rc8, out8 = cli("run")
        del cli_env["BACKUP_MAX_INCREMENTAL_ENTRIES"]
        record("H2 çok değişiklik olan günde artımlı yerine tam yedek alınır (eşik 2 ile)",
               rc8 == 0 and "tam yedek" in out8 and "değişiklik var" in out8, out8.splitlines()[0][:220] if out8 else "")

        # ---- audit trail rewritten consistently (every hash recomputed): only the anchors can tell
        a1 = bs.check_audit_anchors(cfg)
        rows = list(admin[DB].audit_logs.find({"seq": {"$exists": True}}, {"_id": 0}).sort("seq", 1))
        anchor_seq = min(a["seq"] for c in bs.chains(cfg.root) for m in bs.chain_steps(cfg.root, c)
                         if (a := m.get("audit_anchor")))
        prev = rows[anchor_seq - 2]["hash"] if anchor_seq > 1 else audit_chain.GENESIS
        for r in rows[anchor_seq - 1:]:
            if r["seq"] == anchor_seq:
                r["label"] = "sonradan değiştirildi"
            r["prev"] = prev
            r["hash"] = audit_chain.entry_hash(prev, r)
            admin[DB].audit_logs.update_one({"seq": r["seq"]}, {"$set": {"label": r["label"], "prev": r["prev"], "hash": r["hash"]}})
            prev = r["hash"]
        a2 = bs.check_audit_anchors(cfg)
        record("D6 denetim kaydı baştan tutarlı biçimde yeniden yazılırsa yedeklerdeki çapalar fark eder",
               a1["ok"] and a2["chain"]["ok"] and not a2["ok"] and a2["mismatched_count"] >= 1,
               f"önce: {a1['anchors']} çapa tamam; yeniden yazımdan sonra zincir kendi içinde 'geçerli': {a2['chain']['ok']}, "
               f"tutmayan çapa: {a2['mismatched_count']}")

        if args.auth:
            checks = auth.check(envp, DB)
            bad = [c for c in checks if not c["ok"]]
            record("G1 MongoDB yetki kontrolleri (salt okunur, canlıda da güvenli)", not bad,
                   f"{len(checks) - len(bad)}/{len(checks)} tamam" + (f"; HATALI: {bad}" if bad else ""))
            appc = MongoClient(app_uri)
            try:
                appc.drop_database(DB)
                dropped = True
            except OperationFailure as e:
                dropped = e.code != 13
            record("G2 uygulama kullanıcısı veritabanını silemez", not dropped, "")
            record("G3 uygulama kısıtlı kullanıcıyla tüm iş akışlarını yaptı",
                   True, f"{api.calls} API çağrısı hatasız (fotoğraf, olay, kasa, uygulama içi yedek ve geri yükleme dahil)")
        status = bs.status(cfg)
        MEASURES["status_warnings"] = status["warnings"]
        source.close()
    finally:
        if app:
            app.stop()
        src.stop(admin_uri)


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seed", choices=["live", "scale", "empty"], default="empty")
    ap.add_argument("--auth", action="store_true")
    ap.add_argument("--days", type=int, default=3)
    ap.add_argument("--photos-per-day", type=int, default=50)
    ap.add_argument("--scale-uri", default="mongodb://127.0.0.1:27018/?replicaSet=rs-test")
    ap.add_argument("--scale-db", default="cctv_nexus_scale")
    ap.add_argument("--scale-storage")
    ap.add_argument("--workdir")
    ap.add_argument("--keep", action="store_true", help="keep the work folder")
    ap.add_argument("--out")
    a = ap.parse_args()
    if a.days < 3:
        ap.error("--days must be at least 3")
    work = Path(a.workdir) if a.workdir else Path(tempfile.mkdtemp(prefix=f"cctv_drill_{a.seed}{'_auth' if a.auth else ''}_"))
    work.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    try:
        run(a, work)
    except Exception as e:
        record("X çalıştırma hatası", False, f"{type(e).__name__}: {bs.mask_uri(str(e))[:800]}")
        traceback.print_exc()
    finally:
        if not a.keep:
            shutil.rmtree(work, ignore_errors=True)
    failed = [r for r in RESULTS if r["result"] != "PASS"]
    report = {"seed": a.seed, "auth": a.auth, "days": a.days, "photos_per_day": a.photos_per_day,
              "seconds": round(time.monotonic() - started, 1), "results": RESULTS, "measures": MEASURES,
              "work": str(work) if a.keep else "(silindi)"}
    if a.out:
        Path(a.out).write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    say(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} kontrol geçti; {report['seconds']} sn")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
