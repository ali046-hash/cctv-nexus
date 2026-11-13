"""MongoDB users with only the privileges each program needs.

Prepared and tested on test instances (tools/backup_drill.py --auth). Switching authentication on
for the live server is a separate step that needs the owner's approval
(see docs/mongodb-kimlik-dogrulama.md).

    python tools/mongo_auth_setup.py create --uri "mongodb://127.0.0.1:27017/?replicaSet=rs0" --db cctv_nexus --out <folder>
    python tools/mongo_auth_setup.py check  --env <folder>/mongo-users.env --db cctv_nexus

create  works while authentication is still off, or on a server that has authentication on but no
        users yet (MongoDB's localhost exception allows the first user). Users that already exist
        keep their passwords unless --rotate is given. Passwords (32 random characters) are written
        only to <folder>/mongo-users.env, readable by its owner; nothing is printed.
check   read-only: every test either only reads or targets a record/collection that does not
        exist, so it is safe on a live server.

Users
  cctv_admin    root: user management and maintenance only; keep its password offline
  cctv_app      the web application: reads its database; writes the business collections;
                audit_logs and email_logs: add only (cannot change or delete an entry)
  cctv_backup   the backup tool: MongoDB's built-in read-only "backup" role (includes the oplog)
  cctv_restore  restores into the application database: built-in "restore" role + read
"""
import argparse
import os
import secrets
import sys
from pathlib import Path

from pymongo import MongoClient
from pymongo.errors import OperationFailure, PyMongoError

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from backup import APP_COLLECTIONS, APPEND_ONLY  # noqa: E402

APP_ROLE = "cctvApp"
WRITE = ["find", "insert", "update", "remove", "createIndex", "dropIndex", "listIndexes", "createCollection", "collStats"]
APPEND = ["find", "insert", "createIndex", "listIndexes", "createCollection", "collStats"]
KEYS = {"cctv_admin": "MONGO_ADMIN_URL", "cctv_app": "MONGO_URL", "cctv_backup": "BACKUP_MONGO_URL",
        "cctv_restore": "RESTORE_MONGO_URL"}


def app_privileges(db: str) -> list:
    privs = [{"resource": {"db": db, "collection": ""},
              "actions": ["find", "listCollections", "listIndexes", "collStats", "dbStats"]}]
    for name in sorted(APP_COLLECTIONS):
        privs.append({"resource": {"db": db, "collection": name}, "actions": APPEND if name in APPEND_ONLY else WRITE})
    return privs


def user_roles(db: str) -> dict:
    return {
        "cctv_admin": [{"role": "root", "db": "admin"}],
        "cctv_app": [{"role": APP_ROLE, "db": "admin"}],
        "cctv_backup": [{"role": "backup", "db": "admin"}],
        "cctv_restore": [{"role": "restore", "db": "admin"}, {"role": "read", "db": db}],
    }


def with_user(base: str, user: str, password: str) -> str:
    """mongodb://host:port/?opts -> mongodb://user:password@host:port/?opts&authSource=admin"""
    scheme, rest = base.split("://", 1)
    rest = rest.split("@", 1)[-1]
    sep = "&" if "?" in rest else ("?" if "/" in rest else "/?")
    if "authSource=" not in rest:
        rest = rest + sep + "authSource=admin"
    return f"{scheme}://{user}:{password}@{rest}"


def read_env(path: Path) -> dict:
    out = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip()
    return out


def _password_of(uri: str | None) -> str | None:
    if not uri or "://" not in uri or "@" not in uri:
        return None
    creds = uri.split("://", 1)[1].split("@", 1)[0]
    return creds.split(":", 1)[1] if ":" in creds else None


def create(base_uri: str, db: str, out: Path, rotate: bool = False) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    env_path = out / "mongo-users.env"
    env = read_env(env_path)
    passwords = {u: (None if rotate else _password_of(env.get(k))) or secrets.token_urlsafe(24) for u, k in KEYS.items()}
    admin_uri = with_user(base_uri, "cctv_admin", passwords["cctv_admin"])

    plain = MongoClient(base_uri, serverSelectionTimeoutMS=10000)
    try:
        plain.admin.command("createUser", "cctv_admin", pwd=passwords["cctv_admin"], roles=user_roles(db)["cctv_admin"])
    except OperationFailure as e:
        if e.code == 51003:  # already exists: its password is the one in the env file
            if rotate:
                plain.admin.command("updateUser", "cctv_admin", pwd=passwords["cctv_admin"])
        elif e.code != 13:  # 13: authentication already on and users exist -> use the admin from the env file
            raise
    finally:
        plain.close()

    c = MongoClient(admin_uri, serverSelectionTimeoutMS=10000)
    try:
        roles = c.admin.command("rolesInfo", APP_ROLE)["roles"]
        if roles:
            c.admin.command("updateRole", APP_ROLE, privileges=app_privileges(db), roles=[])
        else:
            c.admin.command("createRole", APP_ROLE, privileges=app_privileges(db), roles=[])
        for user, roles_ in user_roles(db).items():
            if user == "cctv_admin":
                continue
            exists = c.admin.command("usersInfo", user)["users"]
            if not exists:
                c.admin.command("createUser", user, pwd=passwords[user], roles=roles_)
            else:
                upd = {"roles": roles_}
                if rotate or not _password_of(env.get(KEYS[user])):
                    upd["pwd"] = passwords[user]
                c.admin.command("updateUser", user, **upd)
    finally:
        c.close()

    lines = ["# CCTV Nexus MongoDB users. Keep this file private (owner read-only).",
             "# MONGO_URL is the web application's connection; BACKUP_MONGO_URL the backup tool's."]
    lines += [f"{KEYS[u]}={with_user(base_uri, u, passwords[u])}" for u in KEYS]
    tmp = env_path.with_name(env_path.name + ".part")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, env_path)
    return env_path


def _expect(results: list, name: str, fn, codes):
    """codes: expected OperationFailure codes (None = must succeed)."""
    try:
        fn()
        ok, detail = codes is None, "izin verildi"
    except OperationFailure as e:
        ok, detail = codes is not None and e.code in codes, f"reddedildi (kod {e.code})"
    except PyMongoError as e:
        ok, detail = False, f"hata: {type(e).__name__}"
    results.append({"check": name, "ok": ok, "detail": detail})


def check(env_path: Path, db: str) -> list:
    """Read-only privilege checks; safe on a live server."""
    env = read_env(env_path)
    res: list = []
    app, backup, restore = (MongoClient(env[k], serverSelectionTimeoutMS=8000) for k in ("MONGO_URL", "BACKUP_MONGO_URL", "RESTORE_MONGO_URL"))
    base = env["MONGO_URL"].split("://", 1)[0] + "://" + env["MONGO_URL"].split("@", 1)[1]
    anon = MongoClient(base, serverSelectionTimeoutMS=8000)
    wrong = MongoClient(env["MONGO_URL"].replace(_password_of(env["MONGO_URL"]), "yanlis-sifre-123"), serverSelectionTimeoutMS=8000)
    nothing = {"_id": "__auth_check_no_such_record__"}
    try:
        _expect(res, "şifresiz bağlantı veri okuyamaz", lambda: anon[db].users.find_one(), (13,))
        _expect(res, "yanlış şifre reddedilir", lambda: wrong[db].users.find_one(), (18,))
        _expect(res, "uygulama: kendi veritabanını okur", lambda: app[db].users.find_one({}, {"_id": 1}), None)
        _expect(res, "uygulama: iş kaydı yazma yetkisi var", lambda: app[db].logs.update_one(nothing, {"$set": {"x": 1}}), None)
        _expect(res, "uygulama: denetim kaydını DEĞİŞTİREMEZ", lambda: app[db].audit_logs.update_one(nothing, {"$set": {"x": 1}}), (13,))
        _expect(res, "uygulama: denetim kaydını SİLEMEZ", lambda: app[db].audit_logs.delete_one(nothing), (13,))
        _expect(res, "uygulama: e-posta kaydını SİLEMEZ", lambda: app[db].email_logs.delete_one(nothing), (13,))
        _expect(res, "uygulama: tablo silemez", lambda: app[db]["__auth_check_no_such_collection__"].drop(), (13,))
        _expect(res, "uygulama: kullanıcı listesini (admin) okuyamaz", lambda: app.admin["system.users"].find_one(), (13,))
        _expect(res, "uygulama: başka veritabanını okuyamaz", lambda: app["config"]["settings"].find_one(), (13,))
        _expect(res, "uygulama: veritabanı kullanıcılarını göremez", lambda: app.admin.command("usersInfo", "cctv_admin"), (13,))
        _expect(res, "yedek: oplog'u okur", lambda: backup.local["oplog.rs"].find_one({}, {"ts": 1}), None)
        _expect(res, "yedek: uygulama verisini okur", lambda: backup[db].users.find_one({}, {"_id": 1}), None)
        _expect(res, "yedek: yazamaz", lambda: backup[db].logs.update_one(nothing, {"$set": {"x": 1}}), (13,))
        _expect(res, "geri yükleme: okur", lambda: restore[db].users.find_one({}, {"_id": 1}), None)
    finally:
        for c in (app, backup, restore, anon, wrong):
            c.close()
    return res


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create")
    c.add_argument("--uri", required=True, help="bağlantı (kullanıcı adı/şifre olmadan)")
    c.add_argument("--db", required=True)
    c.add_argument("--out", required=True)
    c.add_argument("--rotate", action="store_true", help="tüm şifreleri yenile")
    k = sub.add_parser("check")
    k.add_argument("--env", required=True)
    k.add_argument("--db", required=True)
    a = ap.parse_args()
    if a.cmd == "create":
        path = create(a.uri, a.db, Path(a.out), a.rotate)
        print(f"Kullanıcılar hazır. Bağlantı bilgileri (şifreler) yalnızca şu dosyada: {path}")
        return 0
    results = check(Path(a.env), a.db)
    for r in results:
        print(f"[{'TAMAM' if r['ok'] else 'HATA '}] {r['check']}: {r['detail']}")
    return 0 if all(r["ok"] for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
