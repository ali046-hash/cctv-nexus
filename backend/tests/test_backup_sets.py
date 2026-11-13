"""Backup sets (weekly full + daily incremental): the parts that need no MongoDB server.
The database side is exercised against real MongoDB instances by tools/backup_drill.py."""
import json
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

import audit_chain
import backup_sets as bs


def test_passwords_never_reach_logs_or_command_lines():
    uri = "mongodb://cctv_backup:S3cr%40t:x@127.0.0.1:27017/?authSource=admin&replicaSet=rs0"
    assert bs.mask_uri(uri) == "mongodb://cctv_backup:***@127.0.0.1:27017/?authSource=admin&replicaSet=rs0"
    bare, pw = bs.split_password(uri)
    assert bare == "mongodb://cctv_backup@127.0.0.1:27017/?authSource=admin&replicaSet=rs0" and pw == "S3cr@t:x"
    assert bs.split_password("mongodb://127.0.0.1:27017/?replicaSet=rs0") == ("mongodb://127.0.0.1:27017/?replicaSet=rs0", None)


def _photo(storage, rel, data):
    p = storage / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def test_vault_copies_each_photo_once_and_records_its_sha256(tmp_path):
    storage, root = tmp_path / "storage", tmp_path / "root"
    a = _photo(storage, "app/uploads/u1/a.jpg", b"A" * 100)
    _photo(storage, "app/thumbs/a.jpg", b"t" * 10)
    files = [{"path": "app/uploads/u1/a.jpg", "sha256": bs.sha256_file(a)}, {"path": "app/thumbs/a.jpg", "sha256": ""},
             {"path": "app/uploads/u1/gone.jpg", "sha256": "x"}, {"path": "../../escape.jpg", "sha256": ""}]
    v = bs.Vault(root)
    first = v.sync(files, storage, "c1", 0)
    assert (first["copied"], first["missing_on_server"], first["invalid_paths"]) == (2, 1, 1)
    assert (root / "photos" / "app/uploads/u1/a.jpg").read_bytes() == b"A" * 100
    assert v.ledger()["app/uploads/u1/a.jpg"]["sha256"] == bs.sha256_file(a)
    second = v.sync(files, storage, "c1", 1)
    assert (second["copied"], second["already_in_vault"]) == (0, 2)


def test_vault_reports_a_photo_changed_after_upload(tmp_path):
    storage, root = tmp_path / "storage", tmp_path / "root"
    _photo(storage, "app/uploads/u1/b.jpg", b"changed")
    rep = bs.Vault(root).sync([{"path": "app/uploads/u1/b.jpg", "sha256": "0" * 64}], storage)
    assert rep["changed_since_upload_count"] == 1 and rep["copied"] == 1


def test_deep_vault_check_finds_damage_and_heals_from_the_server(tmp_path):
    storage, root = tmp_path / "storage", tmp_path / "root"
    _photo(storage, "app/uploads/u1/c.jpg", b"C" * 64)
    v = bs.Vault(root)
    v.sync([{"path": "app/uploads/u1/c.jpg", "sha256": ""}], storage)
    stored = root / "photos" / "app/uploads/u1/c.jpg"
    stored.write_bytes(b"X" + b"C" * 63)  # same size, one byte different
    assert v.verify(deep=False)["damaged"] == 0  # a size check cannot see it
    rep = v.verify(deep=True, storage_dir=storage, heal=True)
    assert rep["damaged"] == 1 and rep["healed"] == 1
    assert v.verify(deep=True)["ok"] == 1 and stored.read_bytes() == b"C" * 64


def _fake_chain(root, chain="20261115T030000Z"):
    base = root / "sets" / chain
    full = base / "full" / "db"
    full.mkdir(parents=True)
    (full / "logs.bson.gz").write_bytes(b"full-data")
    inc = base / "inc-0001" / "local"
    inc.mkdir(parents=True)
    (inc / "oplog.rs.bson.gz").write_bytes(b"inc-data")
    steps = [("full.json", {"kind": "full", "step": 0, "ts": {"t": 100, "i": 1}, "ts_iso": "2026-11-15T03:00:00+00:00",
                            "files": bs.files_manifest(base, base / "full")}),
             ("inc-0001.json", {"kind": "incremental", "step": 1, "from_ts": {"t": 100, "i": 1}, "ts": {"t": 200, "i": 1},
                                "ts_iso": "2026-11-16T03:00:00+00:00", "entries": 3, "files": bs.files_manifest(base, base / "inc-0001")})]
    for name, m in steps:
        bs.write_json_atomic(base / name, {"chain": chain, **m})
    return base


def test_verify_finds_changed_missing_and_out_of_order_backup_files(tmp_path):
    root = tmp_path / "root"
    base = _fake_chain(root)
    assert bs.verify_root(root)["ok"] is True
    (base / "inc-0001" / "local" / "oplog.rs.bson.gz").write_bytes(b"inc-dat4")  # same size, other content
    rep = bs.verify_root(root)
    assert not rep["ok"] and any("SHA-256" in p for p in rep["problems"])
    (base / "inc-0001" / "local" / "oplog.rs.bson.gz").write_bytes(b"inc-data")
    m = json.loads((base / "inc-0001.json").read_text(encoding="utf-8"))
    m["from_ts"] = {"t": 150, "i": 1}  # does not start where the full ended
    bs.write_json_atomic(base / "inc-0001.json", m)
    assert any("zincir kopuk" in p for p in bs.verify_root(root)["problems"])
    (base / "inc-0001.json").unlink()
    (base / "full" / "db" / "logs.bson.gz").unlink()
    assert any("dosya yok" in p for p in bs.verify_root(root)["problems"])


def test_a_changed_or_unreadable_manifest_is_reported(tmp_path):
    root = tmp_path / "root"
    base = _fake_chain(root)
    m = json.loads((base / "full.json").read_text(encoding="utf-8"))
    m["self_sha256"] = bs.manifest_digest(m)
    bs.write_json_atomic(base / "full.json", m)
    assert bs.verify_root(root)["ok"] is True
    m["ts_iso"] = "2026-11-15T04:00:00+00:00"  # still valid JSON, but not what was written
    bs.write_json_atomic(base / "full.json", m)
    assert any("kendi SHA-256" in p for p in bs.verify_root(root)["problems"])
    (base / "full.json").write_bytes(b"\x1f\x8b not json")
    assert any("okunamıyor" in p for p in bs.verify_root(root)["problems"])


def test_copy_to_nas_verifies_never_deletes_and_repairs_on_deep_sync(tmp_path):
    root, nas = tmp_path / "root", tmp_path / "nas"
    _fake_chain(root)
    storage = tmp_path / "storage"
    _photo(storage, "app/uploads/u1/d.jpg", b"D" * 50)
    bs.Vault(root).sync([{"path": "app/uploads/u1/d.jpg", "sha256": ""}], storage)
    (nas / "keep-me.txt").parent.mkdir(parents=True)
    (nas / "keep-me.txt").write_text("not ours")
    with pytest.raises(bs.BackupError):
        bs.sync_copy(root, nas)  # same disk as the backups: not an outside copy
    first = bs.sync_copy(root, nas, allow_same_volume=True)  # the test has one disk
    assert first["ok"] and first["copied"] >= 5 and not first["failed"]
    assert bs.verify_root(nas, deep_photos=True)["ok"] is True
    again = bs.sync_copy(root, nas, allow_same_volume=True)
    assert again["copied"] == 0 and (nas / "keep-me.txt").exists()
    copy = nas / "photos" / "app/uploads/u1/d.jpg"
    copy.write_bytes(b"E" * 50)  # damage on the NAS, same size
    assert not bs.verify_root(nas, deep_photos=True)["ok"]
    assert bs.sync_copy(root, nas, allow_same_volume=True)["copied"] == 0  # a normal copy compares sizes only
    assert bs.sync_copy(root, nas, deep=True, allow_same_volume=True)["copied"] == 1 and copy.read_bytes() == b"D" * 50


def test_a_damaged_local_set_is_not_spread_to_the_copies(tmp_path):
    root, nas = tmp_path / "root", tmp_path / "nas"
    base = _fake_chain(root)
    (base / "full" / "db" / "logs.bson.gz").write_bytes(b"full-dat4")
    rep = bs.sync_copy(root, nas, deep=True, allow_same_volume=True)
    assert not rep["ok"] and rep["source_problems"] and not (nas / "sets").exists()


def test_unreachable_copy_target_is_an_error(tmp_path):
    with pytest.raises(bs.BackupError):
        bs.sync_copy(tmp_path / "root", tmp_path / "no-such-share" / "folder")


def test_nothing_to_copy_is_an_error_not_an_empty_success(tmp_path):
    (tmp_path / "usb").mkdir()
    with pytest.raises(bs.BackupError, match="önce bir tam yedek"):
        bs.sync_copy(tmp_path / "root", tmp_path / "usb", label="offline", allow_same_volume=True)


def test_without_a_fresh_outside_copy_the_backups_do_not_count_as_safe(tmp_path):
    now = datetime(2026, 11, 20, 9, 0, tzinfo=timezone.utc)
    recent = {"chain": "c", "last_full": {"at": "2026-11-20T01:00:00+00:00"}, "last_run": {"ok": True, "at": "2026-11-20T01:00:00+00:00"},
              "last_drill": {"ok": True, "at": "2026-11-20T01:01:00+00:00"}}
    only_local = bs.state_checks(_cfg(tmp_path), recent, now)[0]
    assert any("harici kopya yok" in p for p in only_local)
    with_usb = {**recent, "last_offline": {"ok": True, "at": "2026-11-18T08:00:00+00:00"}}
    assert not any("harici kopya" in p for p in bs.state_checks(_cfg(tmp_path), with_usb, now)[0])
    old_usb = {**recent, "last_offline": {"ok": True, "at": "2026-11-01T08:00:00+00:00"}}  # more than 8 days
    assert any("harici kopya yok" in p for p in bs.state_checks(_cfg(tmp_path), old_usb, now)[0])
    nas_cfg = _cfg(tmp_path, nas=tmp_path / "nas")
    with_nas = {**recent, "last_sync": {"ok": True, "at": "2026-11-20T01:02:00+00:00"}}
    assert not any("harici kopya" in p for p in bs.state_checks(nas_cfg, with_nas, now)[0])


def test_external_target_check(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path)
    cfg.root.mkdir()
    usb = tmp_path / "usb" / "CCTV-YEDEK"
    usb.parent.mkdir()
    same_disk = bs.check_target(cfg, usb, prepare=True, label="CCTV-YEDEK-1")
    assert not same_disk["ok"] and any(c["check"] == "ayrı birim" and not c["ok"] for c in same_disk["checks"])
    assert any(c["check"].startswith("yazma") and c["ok"] for c in same_disk["checks"])
    disk_id = same_disk["disk"]["id"]
    assert not list(usb.glob(".cctv-write-test-*"))  # the test file is removed
    monkeypatch.setattr(bs, "volume_of", lambda p: "E:" if str(p).startswith(str(usb)) else "C:")
    monkeypatch.setattr(bs, "drive_info", lambda p: {"type": "çıkarılabilir disk", "filesystem": "exFAT", "disk": 1, "system_disk": 0})
    ready = bs.check_target(cfg, usb, prepare=True)
    assert ready["ok"] and ready["disk"]["id"] == disk_id  # prepared once, keeps its identity
    monkeypatch.setattr(bs, "drive_info", lambda p: {"type": "sabit disk", "filesystem": "NTFS", "disk": 0, "system_disk": 0})
    assert not bs.check_target(cfg, usb)["ok"]  # another partition of the same physical disk
    assert not bs.check_target(cfg, tmp_path / "missing" / "x")["ok"]


def test_only_one_backup_job_at_a_time_and_stale_locks_are_taken_over(tmp_path):
    with bs.RunLock(tmp_path):
        with pytest.raises(bs.BackupError):
            with bs.RunLock(tmp_path):
                pass
    (tmp_path / "backup.lock").write_text(json.dumps({"pid": 999999, "at": "x"}))  # no such process
    with bs.RunLock(tmp_path):
        pass
    assert not (tmp_path / "backup.lock").exists()


def test_scheduled_run_takes_a_full_backup_weekly_and_when_needed():
    tz = ZoneInfo("Europe/Nicosia")
    sunday = datetime(2026, 11, 15, 3, 0, tzinfo=tz)
    assert sunday.weekday() == 6
    assert bs.decide({}, sunday, 6) == "ilk tam yedek"
    state = {"chain": "c", "last_full": {"at": (sunday - timedelta(days=7)).isoformat()}}
    assert bs.decide(state, sunday, 6) == "haftalık tam yedek günü"
    state["last_full"]["at"] = (sunday - timedelta(hours=1)).isoformat()
    assert bs.decide(state, sunday, 6) is None  # already done today
    monday = sunday + timedelta(days=1)
    state["last_full"]["at"] = (sunday - timedelta(days=7)).isoformat()
    assert bs.decide(state, monday, 6) == "son tam yedek 7 günden eski"  # the weekly run was missed
    state["last_full"]["at"] = sunday.isoformat()
    assert bs.decide(state, monday, 6) is None
    assert bs.decide(state, monday, 7) == "her gece tam yedek ayarı"  # no incremental chain at all


def test_restore_check_covers_empty_collections_indexes_and_options():
    exp = {"logs": {"indexes": ['{"key": {"_id": 1}}', '{"key": {"date": -1}}'], "options": "{}"},
           "visitors": {"indexes": ['{"key": {"_id": 1}}'], "options": "{}"}}  # empty: no records to compare
    assert bs.compare_layout(exp, json.loads(json.dumps(exp)))["ok"] is True
    r = bs.compare_layout(exp, {"logs": exp["logs"]})
    assert r["ok"] is False and any("visitors" in d and "YOK" in d for d in r["differences"])
    lost_index = {**exp, "logs": {"indexes": ['{"key": {"_id": 1}}'], "options": "{}"}}
    assert any("indeks" in d for d in bs.compare_layout(exp, lost_index)["differences"])
    assert bs.compare_layout(None, exp)["ok"] is None  # backups made before this check existed


def test_point_in_time_replay_stops_before_the_first_later_entry(tmp_path):
    import bson
    from bson.timestamp import Timestamp
    base = datetime(2026, 11, 15, 10, 0, tzinfo=timezone.utc)
    entries = [{"ts": Timestamp(1000 + i, 1), "wall": (base + timedelta(minutes=i)).replace(tzinfo=None), "op": "n"} for i in range(5)]
    f = tmp_path / "oplog.bson"
    f.write_bytes(b"".join(bson.encode(e) for e in entries))
    assert bs.pitr_limit(f, base + timedelta(minutes=2, seconds=30)) == (Timestamp(1003, 1), 3)
    assert bs.pitr_limit(f, base + timedelta(hours=1)) == (None, 5)


def test_restore_audit_entry_continues_the_chain_like_the_server():
    import server
    first = audit_chain.chain(audit_chain.new_entry("incident", "i1", "create", "op1", "#1"), None)
    second = audit_chain.chain(audit_chain.new_entry("backup", "backup-set", "restore", "backup-cli", "x"),
                               {"seq": first["seq"], "hash": first["hash"]})
    assert second["seq"] == 2 and second["prev"] == first["hash"]
    assert server._audit_hash(second["prev"], second) == second["hash"]
    assert audit_chain.verify_rows([first, second])["ok"] is True
    second["label"] = "changed"
    assert audit_chain.verify_rows([first, second])["problem"] == "content"


def test_status_warns_when_nothing_is_set_up(tmp_path):
    cfg = bs.Config("mongodb://127.0.0.1:1/?serverSelectionTimeoutMS=300", "x", tmp_path / "s", tmp_path / "root")
    st = bs.status(cfg)
    assert any("Henüz tam yedek" in n for n in st["notes"]) and any("NAS" in n for n in st["notes"])
    assert any("bağlanılamadı" in p for p in st["problems"])  # the database is not reachable


def _cfg(tmp_path, nas=None):
    return bs.Config("mongodb://127.0.0.1:1/?serverSelectionTimeoutMS=300", "cctv_nexus", tmp_path / "storage",
                     tmp_path / "root", nas_dir=nas)


def test_app_summary_separates_problems_from_setup_reminders(tmp_path):
    cfg = _cfg(tmp_path)
    assert bs.summary(cfg) == {"configured": False}  # nothing shown before the first server backup
    now = datetime(2026, 11, 20, 9, 0, tzinfo=timezone.utc)
    ok = {"chain": "c", "last_full": {"at": "2026-11-15T01:00:01+00:00"}, "last_incremental": {"at": "2026-11-20T01:00:05+00:00"},
          "last_run": {"ok": True, "at": "2026-11-20T01:00:05+00:00"}, "last_drill": {"ok": True, "at": "2026-11-15T01:01:00+00:00"},
          "last_offline": {"ok": True, "at": "2026-11-16T08:00:00+00:00"}}
    bs.save_state(cfg.root, **ok)
    s = bs.summary(cfg, now)
    assert s["configured"] and s["problems"] == [] and any("NAS" in n for n in s["notes"])
    bs.save_state(cfg.root, last_run={"ok": False, "at": "2026-11-21T01:00:00+00:00"},
                  last_error={"at": "2026-11-21T01:00:00+00:00", "message": "mongodump başarısız"})
    later = bs.summary(cfg, now + timedelta(days=1, hours=2))
    assert any("başarısız" in p for p in later["problems"])
    assert any("26 saatten eski" in p for p in later["problems"])  # nothing succeeded since yesterday
    bs.save_state(cfg.root, last_audit={"ok": False, "at": "2026-11-21T01:00:00+00:00"})
    assert any("Denetim kaydı" in p for p in bs.summary(cfg, now)["problems"])


def test_leftovers_of_an_interrupted_run_are_cleaned_and_finished_backups_kept(tmp_path):
    import os
    import time
    root = tmp_path / "root"
    (root / "sets" / "c1" / "full.part" / "db").mkdir(parents=True)  # a full that never finished
    c2 = root / "sets" / "c2"
    (c2 / "full").mkdir(parents=True)
    (c2 / "full.json").write_text("{}")
    (c2 / "inc-0001").mkdir()
    (c2 / "inc-0001.json").write_text("{}")
    (c2 / "inc-0002.part").mkdir()  # interrupted while dumping
    (c2 / "inc-0003").mkdir()  # interrupted after the rename, before its description was written
    (c2 / "inc-0001.json.part").write_text("{")
    (root / "tmp").mkdir()
    old, new = root / "tmp" / "staging-old", root / "tmp" / "staging-running"
    old.mkdir()
    new.mkdir()
    os.utime(old, (time.time() - 7 * 3600, time.time() - 7 * 3600))
    removed = bs.clean_leftovers(root)
    assert not (root / "sets" / "c1").exists()
    assert sorted(p.name for p in c2.iterdir()) == ["full", "full.json", "inc-0001", "inc-0001.json"]
    assert not old.exists() and new.exists()  # a temporary folder in use is left alone
    assert "sets/c1" in removed and "sets/c2/inc-0003" in removed


class _FakeSource:
    def __init__(self, *a, **k):
        self.db_name = "cctv_nexus"

    def require_replica_set(self):
        pass

    def close(self):
        pass

    def oplog_bounds(self):
        from bson.timestamp import Timestamp
        return Timestamp(1, 1), Timestamp(500, 1)

    def snapshot_time(self):
        from bson.timestamp import Timestamp
        return Timestamp(400, 1)

    def unsupported_ops(self, *a):
        return 0

    def oplog_query(self, after, upto):
        return {"ts": {"$gt": after, "$lte": upto}}


def _failing_tool(*a, **k):
    raise bs.BackupError("mongodump başarısız (çıkış 1): disk dolu")


def test_a_failed_full_backup_leaves_nothing_half_written(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path)
    monkeypatch.setattr(bs, "Source", _FakeSource)
    monkeypatch.setattr(bs.MongoTools, "run", _failing_tool)
    with pytest.raises(bs.BackupError):
        bs.run_full(cfg, "test")
    assert bs.chains(cfg.root) == [] and not (cfg.root / "backup.lock").exists()


def test_a_failed_incremental_leaves_nothing_half_written(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path)
    (cfg.root / "sets" / "c").mkdir(parents=True)
    (cfg.root / "sets" / "c" / "full").mkdir()
    (cfg.root / "sets" / "c" / "full.json").write_text("{}")
    bs.save_state(cfg.root, chain="c", step=0, db="cctv_nexus", last_ts={"t": 100, "i": 1})
    monkeypatch.setattr(bs, "Source", _FakeSource)
    monkeypatch.setattr(bs.MongoTools, "run", _failing_tool)
    with pytest.raises(bs.BackupError):
        bs.run_incremental(cfg)
    assert sorted(p.name for p in (cfg.root / "sets" / "c").iterdir()) == ["full", "full.json"]
    assert bs.load_state(cfg.root)["step"] == 0  # the chain point did not move


def _cli():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(bs.__file__).parent / "tools"))
    import backup_cli
    return backup_cli


def test_failures_are_written_to_the_event_log_without_breaking_the_run(monkeypatch):
    cli = _cli()
    calls = []

    class Done:
        returncode = 0

    monkeypatch.setattr(cli.subprocess, "run", lambda cmd, **k: calls.append(cmd) or Done())
    monkeypatch.setenv("BACKUP_ALERTS", "off")
    assert cli._alert("error", "x") is False and not calls  # switched off: nothing is written
    monkeypatch.delenv("BACKUP_ALERTS")
    assert cli._alert("error", "Yedekleme BAŞARISIZ: mongodb://cctv_backup:gizli@127.0.0.1/x") is True
    cmd = calls[0]
    assert "gizli" not in " ".join(cmd)  # passwords never reach the log
    if cli.os.name == "nt":
        assert cmd[:2] == ["eventcreate", "/L"] and "ERROR" in cmd and cli.EVENT_SOURCE in cmd and "100" in cmd
    else:
        assert cmd[0] == "logger" and "user.err" in cmd

    def boom(*a, **k):
        raise OSError("no event log")

    monkeypatch.setattr(cli.subprocess, "run", boom)
    assert cli._alert("warning", "x") is False  # never raises


def test_a_failed_backup_command_is_recorded_and_alerted(tmp_path, monkeypatch):
    cli = _cli()
    alerts = []
    monkeypatch.setattr(cli, "load_dotenv", lambda *a, **k: None)  # keep the real .env out of the test
    monkeypatch.setattr(cli, "_alert", lambda level, text: alerts.append((level, text)) or True)
    monkeypatch.setenv("MONGO_URL", "mongodb://127.0.0.1:1/?serverSelectionTimeoutMS=300")
    monkeypatch.delenv("BACKUP_MONGO_URL", raising=False)
    monkeypatch.setenv("DB_NAME", "cctv_nexus")
    monkeypatch.setenv("BACKUP_SETS_DIR", str(tmp_path / "root"))
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "storage"))
    assert cli.main(["full"]) == 1
    st = bs.load_state(tmp_path / "root")
    assert st["last_run"]["ok"] is False and "ServerSelectionTimeoutError" in st["last_error"]["message"]
    assert alerts and alerts[0][0] == "error"
    log = next((tmp_path / "root" / "logs").glob("backup-*.log")).read_text(encoding="utf-8")
    assert "\tfull\tHATA\t" in log
    assert bs.summary(bs.Config.from_env())["problems"]  # and the application shows it
