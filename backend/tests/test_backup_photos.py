"""Photos in backups: full package download, package import, mirror folder, restore check."""
import gzip
import io
import zipfile
from datetime import datetime, timedelta, timezone

import jwt
from bson import json_util

import server

PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c636000020000050001e9fadcd80000000049454e44ae426082"
)


def _upload(client, hdr, name="kamera.png", data=PNG):
    r = client.post("/api/uploads", headers=hdr, files={"file": (name, data, "image/png")})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _storage_path(fid):
    return server.STORAGE_DIR / _file_record(fid)["storage_path"]


def _file_record(fid):
    import asyncio
    return asyncio.run(_find(fid))


async def _find(fid):
    # a fresh client on the same in-memory store, independent of the app's event loop
    return await server.db.files.find_one({"id": fid})


def _package(client, hdr, bid):
    r = client.post(f"/api/backups/{bid}/package-ticket", headers=hdr)
    assert r.status_code == 200, r.text
    path = r.json()["path"]
    assert "ticket" not in path and "auth" not in path  # no credential in the address
    r = client.get(f"/api/{path}")  # the one-time cookie authorizes this download
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/zip"
    return r.content


def test_backup_counts_photos_and_package_contains_them(client, admin):
    fid = _upload(client, admin)
    rec = client.post("/api/backups", headers=admin).json()
    assert rec["photos"]["count"] >= 1 and rec["photos"]["missing"] == 0
    z = zipfile.ZipFile(io.BytesIO(_package(client, admin, rec["id"])))
    names = z.namelist()
    assert "database.json.gz" in names
    member = next(n for n in names if fid in n)
    assert z.read(member) == PNG
    dump = json_util.loads(gzip.decompress(z.read("database.json.gz")).decode())
    assert any(f["id"] == fid for f in dump["files"])


def test_package_import_brings_photos_back(client, admin):
    fid = _upload(client, admin, "geri.png")
    bid = client.post("/api/backups", headers=admin).json()["id"]
    package = _package(client, admin, bid)
    f = _storage_path(fid)
    f.unlink()  # simulate a new server / lost disk
    assert client.get(f"/api/uploads/{fid}").status_code == 401  # no header, no access
    r = client.post("/api/backups/import", headers=admin,
                    files={"file": ("yedek.zip", package, "application/zip")})
    assert r.status_code == 200, r.text
    assert r.json()["imported_photos"]["written"] >= 1
    assert f.read_bytes() == PNG
    img = client.get(f"/api/uploads/{fid}", headers=admin)
    assert img.status_code == 200 and img.content == PNG
    # importing again never overwrites, it only reports what already exists
    again = client.post("/api/backups/import", headers=admin, files={"file": ("yedek.zip", package, "application/zip")}).json()
    assert again["imported_photos"]["written"] == 0 and again["imported_photos"]["existing"] >= 1


def test_package_import_ignores_unlisted_and_unsafe_paths(client, admin):
    dump = {"users": [], "files": [{"id": "z1", "storage_path": "../../kaçak.png"}]}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("database.json.gz", gzip.compress(json_util.dumps(dump).encode()))
        z.writestr("photos/../../kaçak.png", b"x")
        z.writestr("photos/cctv-nexus/uploads/x/listede-yok.png", b"x")
    r = client.post("/api/backups/import", headers=admin, files={"file": ("kotu.zip", buf.getvalue(), "application/zip")})
    assert r.status_code == 200
    assert r.json()["imported_photos"] == {"written": 0, "existing": 0, "skipped": 2}
    assert not (server.STORAGE_DIR.parent.parent / "kaçak.png").exists()
    assert not (server.STORAGE_DIR / "cctv-nexus/uploads/x/listede-yok.png").exists()


def test_package_ticket_rules(client, admin, make_user):
    import backup
    bid = client.post("/api/backups", headers=admin).json()["id"]
    other = client.post("/api/backups", headers=admin).json()["id"]
    # no cookie, no download
    client.cookies.clear()
    assert client.get(f"/api/backups/{bid}/package").status_code == 401
    # a ticket for one backup does not open another one
    assert client.post(f"/api/backups/{bid}/package-ticket", headers=admin).status_code == 200
    assert client.get(f"/api/backups/{other}/package").status_code == 401
    # expired ticket
    ticket = client.cookies.get("cctv_pkg", path=f"/api/backups/{bid}/package")
    backup._PKG_TICKETS[ticket]["exp"] = 0
    assert client.get(f"/api/backups/{bid}/package").status_code == 401
    # a fresh ticket works once and only once
    client.post(f"/api/backups/{bid}/package-ticket", headers=admin)
    assert client.get(f"/api/backups/{bid}/package").status_code == 200
    assert client.get(f"/api/backups/{bid}/package").status_code == 401
    client.cookies.clear()
    # the ticket is a cookie, not a login token
    client.post(f"/api/backups/{bid}/package-ticket", headers=admin)
    value = client.cookies.get("cctv_pkg", path=f"/api/backups/{bid}/package")
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {value}"}).status_code == 401
    client.cookies.clear()
    hdr, _ = make_user("yedekyok")
    assert client.post(f"/api/backups/{bid}/package-ticket", headers=hdr).status_code == 403


def test_mirror_copies_backup_and_new_photos_only(client, admin, tmp_path, monkeypatch):
    monkeypatch.setenv("BACKUP_MIRROR_DIR", str(tmp_path))
    fid = _upload(client, admin, "ayna.png")
    rec = client.post("/api/backups", headers=admin).json()
    assert rec["mirror"]["ok"] is True and rec["mirror"]["photos_copied"] >= 1
    assert (tmp_path / "database" / f"{rec['id']}.json.gz").is_file()
    assert (tmp_path / "photos" / _file_record(fid)["storage_path"]).read_bytes() == PNG
    second = client.post("/api/backups", headers=admin).json()
    assert second["mirror"]["photos_copied"] == 0 and second["mirror"]["photos_present"] >= 1
    s = client.get("/api/backups/settings", headers=admin).json()
    assert s["mirror_dir"] == str(tmp_path) and s["last_mirror"]["ok"] is True


def test_mirror_failure_does_not_fail_backup(client, admin, tmp_path, monkeypatch):
    blocker = tmp_path / "dosya"
    blocker.write_text("not a folder")
    monkeypatch.setenv("BACKUP_MIRROR_DIR", str(blocker))
    r = client.post("/api/backups", headers=admin)
    assert r.status_code == 200
    assert r.json()["mirror"]["ok"] is False


def test_restore_reports_missing_photos(client, admin):
    fid = _upload(client, admin, "eksik.png")
    bid = client.post("/api/backups", headers=admin).json()["id"]
    f = _storage_path(fid)
    f.unlink()
    r = client.post(f"/api/backups/{bid}/restore", headers=admin)
    assert r.status_code == 200
    assert r.json()["missing_photos"] >= 1
    f.write_bytes(PNG)
