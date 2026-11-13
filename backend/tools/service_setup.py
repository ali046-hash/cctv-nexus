"""Helper of the installer (deploy/windows/install/install.ps1) and verify.ps1. Runs with the
Python that is installed with CCTV NEXUS; also works on Linux.

    python service_setup.py verify-sums --root DIR
    python service_setup.py make-env --out app.env [--import old.env] [--set KEY=VALUE ...]
                                     [--generate-secrets --admin-password-file FILE]
    python service_setup.py mongod-cfg --out mongod.cfg --dbpath DIR --logpath FILE --port 27017
                                       --replset rs0 --service-name NAME
    python service_setup.py service-conf --out app-service.conf --set key=value ...
    python service_setup.py copy-tree --src DIR --dst DIR [--mongo-data]
    python service_setup.py wait-db --uri URI [--initiate] [--timeout 180]
    python service_setup.py wait-http --url URL [--timeout 180]
    python service_setup.py summary --env-file app.env

Nothing here deletes or changes existing data. A copy goes only into an empty folder, every
copied file is read back and compared (SHA-256) with its source, and the source is only read.
Secrets are never printed: make-env reports key names only.
"""
import argparse
import hashlib
import json
import os
import secrets
import shutil
import sys
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

# Keys that point into an installation: the installer sets them, an imported .env never does
PATH_KEYS = ("STORAGE_DIR", "BACKUP_SETS_DIR", "MONGO_TOOLS_DIR", "MONGOD_PATH", "FRONTEND_DIR", "NAME_TABLE_PATH",
             "BACKUP_EVENT_SOURCE")
CHUNK = 1024 * 1024


def fail(msg: str, code: int = 1):
    print(f"HATA: {msg}", file=sys.stderr)
    sys.exit(code)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


# ---------------- release integrity ----------------

def read_sums(root: Path) -> dict:
    sums = {}
    for line in (root / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines():
        if line.strip():
            digest, rel = line.split("  ", 1)
            sums[rel] = digest
    return sums


def verify_sums(root: Path) -> dict:
    """Every file listed in SHA256SUMS.txt is present and unchanged; files that are not listed are
    reported (compiled .pyc files, which the installer creates, are expected)."""
    sums = read_sums(root)
    bad, missing = [], []
    for rel, digest in sums.items():
        p = root / rel
        if not p.is_file():
            missing.append(rel)
        elif sha256_file(p) != digest:
            bad.append(rel)
    listed = set(sums) | {"SHA256SUMS.txt"}
    extra = [str(p.relative_to(root)).replace("\\", "/") for p in root.rglob("*")
             if p.is_file() and p.suffix != ".pyc" and str(p.relative_to(root)).replace("\\", "/") not in listed]
    return {"files": len(sums), "changed": bad, "missing": missing, "extra": extra[:50],
            "ok": not bad and not missing}


# ---------------- configuration files ----------------

def env_quote(value: str) -> str:
    """python-dotenv: single quotes keep backslashes as they are (Windows paths)."""
    if "'" not in value:
        return f"'{value}'"
    if '"' not in value and "\\" not in value:
        return f'"{value}"'
    raise ValueError("a value holds both quote kinds")


PUBLIC_KEYS = ("HOST", "PORT", "DB_NAME", "APP_NAME", "SSL_CERTFILE")


def make_env(out: Path, import_file: Path | None, sets: list[str], generate_jwt: bool, admin_pw_file: Path | None) -> dict:
    """Writes the application settings. Keeps what `out` already holds (upgrade), takes an older
    .env's settings except installation paths (moving a system), then applies --set (an empty
    value removes the key). Generates JWT_SECRET when missing, and with admin_pw_file the first
    admin password of a new installation (written to that file, never printed)."""
    from dotenv import dotenv_values

    values: dict[str, str] = {}
    if out.is_file():
        values.update({k: v for k, v in dotenv_values(out).items() if v is not None})
    if import_file:
        if not import_file.is_file():
            fail(f"Aktarılacak ayar dosyası yok: {import_file}")
        values.update({k: v for k, v in dotenv_values(import_file).items() if v is not None and k not in PATH_KEYS})
    for item in sets:
        key, _, value = item.partition("=")
        if not key:
            fail(f"Geçersiz --set: {item}")
        if value == "":
            values.pop(key, None)
        else:
            values[key] = value
    generated = []
    if generate_jwt and len(values.get("JWT_SECRET") or "") < 32:
        values["JWT_SECRET"] = secrets.token_urlsafe(48)
        generated.append("JWT_SECRET")
    if admin_pw_file and not values.get("ADMIN_PASSWORD"):
        pw = secrets.token_urlsafe(9) + str(secrets.randbelow(10)) + "a"
        values["ADMIN_PASSWORD"] = pw
        generated.append("ADMIN_PASSWORD")
        admin_pw_file.parent.mkdir(parents=True, exist_ok=True)
        admin_pw_file.write_text(
            "CCTV NEXUS ilk admin şifresi (kullanıcı adı: admin)\n"
            f"{pw}\n\nİlk girişte yeni şifre istenir. Girişten sonra bu dosyayı silin.\n", encoding="utf-8")
    lines = ["# CCTV NEXUS uygulama ayarları. Kurulum betiği yazar; yol ayarlarını elle değiştirmeyin.",
             "# Bu dosyada gizli anahtarlar var: yalnızca yöneticiler ve uygulama hizmeti okuyabilir."]
    lines += [f"{k}={env_quote(v)}" for k, v in values.items()]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"file": str(out), "keys": sorted(values), "generated": generated,
            "public": {k: values[k] for k in PUBLIC_KEYS if k in values}}


def yaml_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def mongod_cfg(out: Path, dbpath: str, logpath: str, port: int, replset: str, service_name: str) -> dict:
    text = f"""# CCTV NEXUS veritabanı ayarları. Kurulum betiği yazar.
storage:
  dbPath: {yaml_quote(dbpath)}
  oplogMinRetentionHours: 168
systemLog:
  destination: file
  path: {yaml_quote(logpath)}
  logAppend: true
  logRotate: rename
net:
  port: {int(port)}
  bindIp: 127.0.0.1
replication:
  replSetName: {yaml_quote(replset)}
  oplogSizeMB: 5120
processManagement:
  windowsService:
    serviceName: {yaml_quote(service_name)}
"""
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    return {"file": str(out)}


def service_conf(out: Path, sets: list[str]) -> dict:
    lines = ["# CCTV NEXUS hizmet yöneticisi ayarları. Kurulum betiği yazar."]
    for item in sets:
        key, sep, value = item.partition("=")
        if not sep or not key.strip():
            fail(f"Geçersiz --set: {item}")
        if "\n" in value or "\r" in value:
            fail(f"Değer tek satır olmalı: {key}")
        lines.append(f"{key.strip()}={value.strip()}")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"file": str(out), "keys": [i.partition("=")[0] for i in sets]}


# ---------------- copying existing data ----------------

def copy_tree(src: Path, dst: Path, mongo_data: bool) -> dict:
    """Copies src into the empty folder dst and reads every copied file back."""
    if not src.is_dir():
        fail(f"Kaynak klasör yok: {src}")
    if mongo_data:
        lock = src / "mongod.lock"
        if lock.is_file() and lock.stat().st_size > 0:
            fail("Kaynak MongoDB hâlâ çalışıyor ya da temiz kapanmamış (mongod.lock dolu). "
                 "Önce eski MongoDB'yi kapatın; kapalı bir veri klasörü kopyalanmalı.")
        if not (src / "WiredTiger").is_file():
            fail(f"Bu bir MongoDB veri klasörü değil: {src}")
    if dst.exists() and any(dst.iterdir()):
        fail(f"Hedef klasör boş değil: {dst}. Var olan veri üzerine kopyalanmaz.")
    started = time.monotonic()
    files, total, mismatched = 0, 0, []
    for p in sorted(src.rglob("*")):
        rel = p.relative_to(src)
        q = dst / rel
        if p.is_dir():
            q.mkdir(parents=True, exist_ok=True)
            continue
        q.parent.mkdir(parents=True, exist_ok=True)
        h = hashlib.sha256()
        with open(p, "rb") as fin, open(q, "wb") as fout:
            for block in iter(lambda: fin.read(CHUNK), b""):
                h.update(block)
                fout.write(block)
        shutil.copystat(p, q)
        if sha256_file(q) != h.hexdigest():
            mismatched.append(str(rel))
        files += 1
        total += p.stat().st_size
    report = {"src": str(src), "dst": str(dst), "files": files, "bytes": total,
              "seconds": round(time.monotonic() - started, 1), "mismatched": mismatched, "ok": not mismatched}
    if mismatched:
        print(json.dumps(report, ensure_ascii=False, indent=1))
        fail(f"{len(mismatched)} dosya kopyada kaynağından farklı.")
    return report


# ---------------- waiting for the services ----------------

def wait_db(uri: str, timeout: float, initiate: bool) -> dict:
    from pymongo import MongoClient, uri_parser
    from pymongo.errors import OperationFailure, PyMongoError

    parsed = uri_parser.parse_uri(uri)
    host, port = parsed["nodelist"][0]
    replset = parsed["options"].get("replicaset")
    kw = {}
    if parsed.get("username"):
        kw = {"username": parsed["username"], "password": parsed["password"],
              "authSource": parsed["options"].get("authsource", "admin")}
    client = MongoClient(host, port, directConnection=True, serverSelectionTimeoutMS=2000, appname="cctv-setup", **kw)
    deadline = time.monotonic() + timeout
    initiated, last = False, ""
    try:
        while time.monotonic() < deadline:
            try:
                hello = client.admin.command("hello")
                if hello.get("isWritablePrimary"):
                    return {"ok": True, "set": hello.get("setName"), "initiated_now": initiated}
                if initiate and replset and not hello.get("setName") and not initiated:
                    try:
                        client.admin.command("replSetInitiate", {"_id": replset, "members": [{"_id": 0, "host": f"{host}:{port}"}]})
                        initiated = True
                    except OperationFailure as e:
                        if e.code != 23:  # AlreadyInitialized
                            raise
                last = f"durum: {hello.get('setName') or 'kopya seti yok'}"
            except PyMongoError as e:
                last = (str(e).splitlines() or [type(e).__name__])[0][:200]
            time.sleep(1)
    finally:
        client.close()
    return {"ok": False, "error": last}


def wait_http(url: str, timeout: float) -> dict:
    import requests
    import urllib3

    urllib3.disable_warnings()  # HTTPS of this computer's own app may use a self-signed certificate
    deadline = time.monotonic() + timeout
    last = ""
    while time.monotonic() < deadline:
        try:
            r = requests.get(url, timeout=5, verify=False)
            if r.status_code == 200:
                return {"ok": True, "status": 200}
            last = f"HTTP {r.status_code}"
        except requests.RequestException as e:
            last = type(e).__name__
        time.sleep(1)
    return {"ok": False, "error": last}


def summary(env_file: Path) -> dict:
    """Read-only: what is in the database (record counts per collection, no record content), the
    audit chain and the replica set state."""
    from dotenv import dotenv_values
    from pymongo import MongoClient

    import audit_chain

    env = dotenv_values(env_file)
    client = MongoClient(env["MONGO_URL"], serverSelectionTimeoutMS=10000, appname="cctv-setup")
    try:
        db = client[env["DB_NAME"]]
        hello = client.admin.command("hello")
        counts = {n: db[n].count_documents({}) for n in sorted(db.list_collection_names()) if not n.startswith("system.")}
        legacy = db.audit_logs.count_documents({"seq": {"$exists": False}})
        rows = list(db.audit_logs.find({"seq": {"$exists": True}}, {"_id": 0}).sort("seq", 1))
        return {"primary": bool(hello.get("isWritablePrimary")), "set": hello.get("setName"), "db": env["DB_NAME"],
                "counts": counts, "audit_chain": audit_chain.verify_rows(rows, legacy)}
    finally:
        client.close()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("verify-sums")
    s.add_argument("--root", required=True)
    s = sub.add_parser("make-env")
    s.add_argument("--out", required=True)
    s.add_argument("--import", dest="import_file")
    s.add_argument("--set", action="append", default=[])
    s.add_argument("--generate-jwt", action="store_true")
    s.add_argument("--admin-password-file")
    s = sub.add_parser("mongod-cfg")
    for name in ("--out", "--dbpath", "--logpath", "--replset", "--service-name"):
        s.add_argument(name, required=True)
    s.add_argument("--port", type=int, required=True)
    s = sub.add_parser("service-conf")
    s.add_argument("--out", required=True)
    s.add_argument("--set", action="append", default=[])
    s = sub.add_parser("copy-tree")
    s.add_argument("--src", required=True)
    s.add_argument("--dst", required=True)
    s.add_argument("--mongo-data", action="store_true")
    s = sub.add_parser("wait-db")
    s.add_argument("--uri", required=True)
    s.add_argument("--initiate", action="store_true")
    s.add_argument("--timeout", type=float, default=180)
    s = sub.add_parser("wait-http")
    s.add_argument("--url", required=True)
    s.add_argument("--timeout", type=float, default=180)
    s = sub.add_parser("summary")
    s.add_argument("--env-file", required=True)
    a = ap.parse_args(argv)

    if a.cmd == "verify-sums":
        out = verify_sums(Path(a.root))
    elif a.cmd == "make-env":
        out = make_env(Path(a.out), Path(a.import_file) if a.import_file else None, a.set, a.generate_jwt,
                       Path(a.admin_password_file) if a.admin_password_file else None)
    elif a.cmd == "mongod-cfg":
        out = mongod_cfg(Path(a.out), a.dbpath, a.logpath, a.port, a.replset, a.service_name)
    elif a.cmd == "service-conf":
        out = service_conf(Path(a.out), a.set)
    elif a.cmd == "copy-tree":
        out = copy_tree(Path(a.src), Path(a.dst), a.mongo_data)
    elif a.cmd == "wait-db":
        out = wait_db(a.uri, a.timeout, a.initiate)
    elif a.cmd == "wait-http":
        out = wait_http(a.url, a.timeout)
    else:
        out = summary(Path(a.env_file))
    print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
    return 0 if out.get("ok", True) else 1


if __name__ == "__main__":
    sys.exit(main())
