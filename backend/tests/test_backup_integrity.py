"""Backup integrity (SHA-256 + re-read + counts), restore verification, disk capacity levels,
and the batch-by-batch backup writer."""
import asyncio
import gzip
import hashlib

from bson import ObjectId, json_util

import backup


def test_dump_writer_writes_the_same_layout_as_before(tmp_path):
    dump = {
        "logs": [{"_id": ObjectId(), "id": str(i), "message": f"kayıt {i} \"tırnak\"\nikinci satır"} for i in range(7)],
        "empty": [],
        "incidents": [{"_id": ObjectId(), "report_no": 1, "images": ["a", "b"]}],
    }
    target = tmp_path / "out.json.gz"
    w = backup.DumpWriter(target)
    for name, rows in dump.items():
        w.begin(name)
        for i in range(0, len(rows), 3):  # several batches per collection
            w.add(rows[i:i + 3])
        w.add([])
    size, digest = w.finish()
    raw = target.read_bytes()
    assert size == len(raw) and digest == hashlib.sha256(raw).hexdigest()
    assert not (tmp_path / "out.json.gz.part").exists()
    # Byte-for-byte the text the old one-piece backup produced, and read back unchanged
    assert gzip.decompress(raw).decode() == json_util.dumps(dump)
    assert backup.load_dump(raw) == dump


def test_dump_writer_with_no_collections(tmp_path):
    w = backup.DumpWriter(tmp_path / "e.json.gz")
    w.finish()
    assert backup.load_dump((tmp_path / "e.json.gz").read_bytes()) == {}


def test_aborted_dump_leaves_no_file(tmp_path):
    target = tmp_path / "x.json.gz"
    w = backup.DumpWriter(target)
    w.begin("logs")
    w.add([{"a": 1}])
    w.abort()
    assert not target.exists() and not (tmp_path / "x.json.gz.part").exists()


def test_photo_paths_are_unique_and_in_order():
    rows = [{"storage_path": p} for p in ["a", "b", "a", "c", "b"]] + [{"x": 1}, "not a record", {"storage_path": ""}]
    assert backup.file_paths(rows) == ["a", "b", "c"]
    many = [{"storage_path": f"p/{i % 30000}"} for i in range(60000)]
    assert len(backup.file_paths(many)) == 30000  # linear time (the old list check took ~16 s for 55,000 photos)


def _storage(tmp_path):
    root = (tmp_path / "storage").resolve()

    def storage_file(path):  # same rule as server._storage_file
        target = (root / path).resolve()
        if root not in target.parents:
            raise ValueError("invalid storage path")
        return target
    return root, storage_file


def test_photo_stats_reads_each_folder_once_and_counts_like_before(tmp_path):
    root, storage_file = _storage(tmp_path)
    for rel, data in (("app/uploads/u1/a.jpg", b"aaaa"), ("app/uploads/u1/b.jpg", b"bb"), ("app/uploads/u2/c.jpg", b"c"),
                      ("top.jpg", b"tttttt")):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(data)
    paths = ["app/uploads/u1/a.jpg", "app/uploads/u1/b.jpg", "app/uploads/u2/c.jpg", "app/uploads/u1/a.jpg",  # repeat
             "app/uploads/u1/gone.jpg", "app/uploads/nofolder/x.jpg", "../outside.jpg", "app/uploads/u1/..", "top.jpg"]
    assert backup.photo_stats(paths, storage_file) == {"count": 5, "bytes": 4 + 2 + 1 + 4 + 6, "missing": 4}


def test_mirror_copies_only_new_or_changed_photos_and_stays_inside(tmp_path):
    root, storage_file = _storage(tmp_path)
    for rel in ("app/uploads/u1/a.jpg", "app/uploads/u1/b.jpg"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(b"x" * 10)
    db_file = tmp_path / "db.json.gz"
    db_file.write_bytes(b"dump")
    mirror = tmp_path / "mirror"
    paths = ["app/uploads/u1/a.jpg", "app/uploads/u1/b.jpg", "app/uploads/u1/missing.jpg", "../../evil.jpg"]
    first = backup.write_mirror(mirror, "b1", db_file, paths, storage_file)
    assert first["photos_copied"] == 2 and first["photos_present"] == 0
    assert (mirror / "database" / "b1.json.gz").read_bytes() == b"dump"
    assert (mirror / "photos" / "app/uploads/u1/a.jpg").read_bytes() == b"x" * 10
    second = backup.write_mirror(mirror, "b2", db_file, paths, storage_file)
    assert second["photos_copied"] == 0 and second["photos_present"] == 2
    (root / "app/uploads/u1/b.jpg").write_bytes(b"y" * 12)  # size differs: copied again
    third = backup.write_mirror(mirror, "b3", db_file, paths, storage_file)
    assert third["photos_copied"] == 1 and (mirror / "photos" / "app/uploads/u1/b.jpg").read_bytes() == b"y" * 12
    assert not (tmp_path / "evil.jpg").exists() and not (mirror.parent / "evil.jpg").exists()
    assert not list(mirror.rglob("*.part"))


def test_backup_record_matches_the_file_on_disk(client, admin):
    import server
    rec = client.post("/api/backups", headers=admin).json()
    path = server._storage_file(rec["storage_path"])
    raw = path.read_bytes()
    assert rec["size"] == len(raw) and rec["sha256"] == hashlib.sha256(raw).hexdigest()
    assert {k: len(v) for k, v in backup.load_dump(raw).items()} == rec["counts"]
    assert rec["snapshot"] is False  # the in-memory test database has no replica set
    assert "seconds" in rec


def test_missing_backup_file_is_reported_and_restore_refuses(client, admin):
    import server
    bid = client.post("/api/backups", headers=admin).json()["id"]
    path = asyncio.run(server.db.backups.find_one({"id": bid}))["storage_path"]
    f = server._storage_file(path)
    original = f.read_bytes()
    users_before = asyncio.run(server.db.users.count_documents({}))
    f.unlink()
    try:
        body = client.get(f"/api/backups/{bid}/verify", headers=admin).json()
        assert body["ok"] is False and body["missing"] is True and body["readable"] is False
        r = client.post(f"/api/backups/{bid}/restore", headers=admin)
        assert r.status_code == 409
        assert asyncio.run(server.db.users.count_documents({})) == users_before
    finally:
        f.write_bytes(original)
    assert client.get(f"/api/backups/{bid}/verify", headers=admin).json()["ok"] is True


def test_every_collection_the_code_uses_is_in_the_database_users_list():
    """The application's MongoDB user may write only APP_COLLECTIONS (tools/mongo_auth_setup.py)."""
    import re
    from pathlib import Path
    names = set()
    for f in ("server.py", "backup.py", "realtime.py", "licensing.py"):
        names |= set(re.findall(r"\bdb\.([a-z_]+)\.", (Path(backup.__file__).parent / f).read_text(encoding="utf-8")))
    assert names and names <= backup.APP_COLLECTIONS, names - backup.APP_COLLECTIONS
    assert backup.APPEND_ONLY <= backup.APP_COLLECTIONS


def test_restore_skips_collections_the_application_does_not_use(client, admin):
    import server
    bid = client.post("/api/backups", headers=admin).json()["id"]
    dump = backup.load_dump(client.get(f"/api/backups/{bid}/download", headers=admin).content)
    dump["status_checks"] = [{"id": "x", "client_name": "eski program"}]  # e.g. left over from another program
    data = gzip.compress(json_util.dumps(dump).encode())
    imported = client.post("/api/backups/import", headers=admin, files={"file": ("eski.json.gz", data, "application/gzip")})
    assert imported.status_code == 200, imported.text
    r = client.post(f"/api/backups/{imported.json()['id']}/restore", headers=admin)
    assert r.status_code == 200, r.text
    assert r.json()["skipped_unknown_collections"] == ["status_checks"] and r.json()["verification"]["ok"] is True
    assert "status_checks" not in asyncio.run(server.db.list_collection_names())


def test_server_backup_status_is_admin_only_and_reads_only_the_backup_folder(client, admin, make_user, tmp_path, monkeypatch):
    import backup_sets
    monkeypatch.setenv("BACKUP_SETS_DIR", str(tmp_path / "not-set-up"))
    assert client.get("/api/backups/server-status", headers=admin).json() == {"configured": False}
    monkeypatch.setenv("BACKUP_SETS_DIR", str(tmp_path / "root"))
    backup_sets.save_state(tmp_path / "root", chain="c", last_run={"ok": False, "at": "2026-11-21T01:00:00+00:00"},
                           last_error={"at": "2026-11-21T01:00:00+00:00", "message": "mongodump başarısız: disk dolu"})
    body = client.get("/api/backups/server-status", headers=admin).json()
    assert body["configured"] is True and any("disk dolu" in p for p in body["problems"])
    hdr, _ = make_user("yedek_durumu_goremez")
    assert client.get("/api/backups/server-status", headers=hdr).status_code == 403


def test_verify_reports_a_good_backup(client, admin):
    bid = client.post("/api/backups", headers=admin).json()["id"]
    r = client.get(f"/api/backups/{bid}/verify", headers=admin)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True and body["readable"] is True and body["counts_match"] is True
    assert body["checksum_ok"] is True and len(body["sha256"]) == 64


def test_verify_detects_a_damaged_backup_file(client, admin):
    bid = client.post("/api/backups", headers=admin).json()["id"]
    rec = client.get(f"/api/backups/{bid}/download", headers=admin)
    assert rec.status_code == 200
    import asyncio
    import server

    async def _path():
        r = await server.db.backups.find_one({"id": bid})
        return server._storage_file(r["storage_path"])

    path = asyncio.run(_path())
    original = path.read_bytes()
    try:
        path.write_bytes(original[:-40] + b"\x00" * 40)  # damage the end of the file
        body = client.get(f"/api/backups/{bid}/verify", headers=admin).json()
        assert body["ok"] is False
        assert body["checksum_ok"] is False or body["readable"] is False
    finally:
        path.write_bytes(original)
    assert client.get(f"/api/backups/{bid}/verify", headers=admin).json()["ok"] is True


def test_checksum_is_recorded_for_a_backup_made_before_checksums(client, admin):
    import asyncio
    import server
    bid = client.post("/api/backups", headers=admin).json()["id"]
    asyncio.run(server.db.backups.update_one({"id": bid}, {"$unset": {"sha256": ""}}))
    first = client.get(f"/api/backups/{bid}/verify", headers=admin).json()
    assert first["ok"] is True and first["sha256_recorded_now"] is True and first["checksum_ok"] is None
    stored = asyncio.run(server.db.backups.find_one({"id": bid}))["sha256"]
    assert stored == first["sha256"]
    second = client.get(f"/api/backups/{bid}/verify", headers=admin).json()
    assert second["checksum_ok"] is True and second["sha256_recorded_now"] is False


def test_verify_is_admin_only(client, admin, make_user):
    hdr, _ = make_user("bütünlük_yok")
    bid = client.post("/api/backups", headers=admin).json()["id"]
    assert client.get(f"/api/backups/{bid}/verify", headers=hdr).status_code == 403
    assert client.get("/api/system/capacity", headers=hdr).status_code == 403


def test_restore_reports_a_verified_result(client, admin):
    bid = client.post("/api/backups", headers=admin).json()["id"]
    r = client.post(f"/api/backups/{bid}/restore", headers=admin)
    assert r.status_code == 200, r.text
    verification = r.json()["verification"]
    assert verification["ok"] is True and verification["mismatch"] == {}


def test_capacity_levels_and_report(client, admin):
    assert backup.capacity_level(69.9) == "ok"
    assert backup.capacity_level(70) == "info"
    assert backup.capacity_level(80) == "warn"
    assert backup.capacity_level(90) == "critical"
    body = client.get("/api/system/capacity", headers=admin).json()
    assert body["overall"] in ("ok", "info", "warn", "critical")
    assert body["disks"] and all({"used_pct", "level", "free_gb", "total_gb"} <= set(d) for d in body["disks"])
