"""The installer helper (tools/service_setup.py) and the service launcher (run.py)."""
import hashlib
import sys
import threading
from pathlib import Path

import pytest
from dotenv import dotenv_values

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "tools"))
import service_setup as ss  # noqa: E402


def test_make_env_moves_settings_but_not_paths(tmp_path):
    old = tmp_path / "old.env"
    old.write_text("MONGO_URL=mongodb://x\nDB_NAME=cctv_nexus\nJWT_SECRET=" + "k" * 40 + "\n"
                   "NAME_PSEUDONYM_KEY=abc\nSTORAGE_DIR=C:\\old\\storage\nPORT=8001\n", encoding="utf-8")
    out = tmp_path / "config" / "app.env"
    res = ss.make_env(out, old, ["STORAGE_DIR=C:\\ProgramData\\CCTV NEXUS\\storage",
                                 "TEMP_DIR=C:\\ProgramData\\CCTV NEXUS\\tmp", "PORT=8001"], True, None)
    values = dotenv_values(out)
    assert values["JWT_SECRET"] == "k" * 40 and res["generated"] == []        # kept, not regenerated
    assert values["NAME_PSEUDONYM_KEY"] == "abc" and values["DB_NAME"] == "cctv_nexus"
    assert values["STORAGE_DIR"] == "C:\\ProgramData\\CCTV NEXUS\\storage"     # the old path is not carried over
    assert values["TEMP_DIR"] == "C:\\ProgramData\\CCTV NEXUS\\tmp"            # "\t" stays a backslash and a t
    assert "ADMIN_PASSWORD" not in values
    assert res["public"]["PORT"] == "8001" and "JWT_SECRET" not in res["public"]


def test_make_env_new_installation_and_removing_a_key(tmp_path):
    out = tmp_path / "app.env"
    pw_file = tmp_path / "ilk-admin-sifresi.txt"
    res = ss.make_env(out, None, ["DB_NAME=cctv_nexus"], True, pw_file)
    values = dotenv_values(out)
    assert set(res["generated"]) == {"JWT_SECRET", "ADMIN_PASSWORD"}
    assert len(values["JWT_SECRET"]) >= 32 and values["ADMIN_PASSWORD"] in pw_file.read_text(encoding="utf-8")
    ss.make_env(out, None, ["ADMIN_PASSWORD="], False, None)                     # after the first start
    values2 = dotenv_values(out)
    assert "ADMIN_PASSWORD" not in values2 and values2["JWT_SECRET"] == values["JWT_SECRET"]


def test_make_env_short_secret_is_replaced(tmp_path):
    old = tmp_path / "old.env"
    old.write_text("JWT_SECRET=short\n", encoding="utf-8")
    res = ss.make_env(tmp_path / "app.env", old, [], True, None)
    assert res["generated"] == ["JWT_SECRET"]


def test_mongod_cfg_quotes_windows_paths(tmp_path):
    out = tmp_path / "mongod.cfg"
    ss.mongod_cfg(out, "C:\\ProgramData\\CCTV NEXUS\\mongodb\\data", "C:\\x'y\\mongod.log", 27017, "rs0", "CCTVNexus-MongoDB")
    text = out.read_text(encoding="utf-8")
    assert "dbPath: 'C:\\ProgramData\\CCTV NEXUS\\mongodb\\data'" in text
    assert "path: 'C:\\x''y\\mongod.log'" in text
    assert "port: 27017" in text and "replSetName: 'rs0'" in text and "bindIp: 127.0.0.1" in text


def test_service_conf_rejects_multiline_values(tmp_path):
    out = tmp_path / "app-service.conf"
    ss.service_conf(out, ["name=CCTVNexus-App", "env.TEMP=C:\\ProgramData\\CCTV NEXUS\\tmp"])
    assert "env.TEMP=C:\\ProgramData\\CCTV NEXUS\\tmp" in out.read_text(encoding="utf-8")
    with pytest.raises(SystemExit):
        ss.service_conf(out, ["args=a\nb"])


def _tree(root: Path):
    (root / "a" / "b").mkdir(parents=True)
    (root / "a" / "b" / "photo.jpg").write_bytes(b"\xff\xd8" + b"x" * 5000)
    (root / "top.txt").write_text("ş", encoding="utf-8")
    (root / "empty").mkdir()


def test_copy_tree_copies_and_verifies(tmp_path):
    src, dst = tmp_path / "src", tmp_path / "dst"
    _tree(src)
    rep = ss.copy_tree(src, dst, mongo_data=False)
    assert rep["ok"] and rep["files"] == 2 and (dst / "empty").is_dir()
    for p in src.rglob("*"):
        if p.is_file():
            q = dst / p.relative_to(src)
            assert hashlib.sha256(q.read_bytes()).digest() == hashlib.sha256(p.read_bytes()).digest()
    with pytest.raises(SystemExit):           # never into a folder that holds data
        ss.copy_tree(src, dst, mongo_data=False)


def test_copy_tree_refuses_a_running_or_wrong_database_folder(tmp_path):
    src = tmp_path / "db"
    src.mkdir()
    (src / "WiredTiger").write_text("WiredTiger", encoding="utf-8")
    (src / "mongod.lock").write_text("1234", encoding="utf-8")       # mongod still running
    with pytest.raises(SystemExit):
        ss.copy_tree(src, tmp_path / "out1", mongo_data=True)
    (src / "mongod.lock").write_text("", encoding="utf-8")           # clean shutdown
    assert ss.copy_tree(src, tmp_path / "out2", mongo_data=True)["ok"]
    other = tmp_path / "photos"
    other.mkdir()
    (other / "x.jpg").write_bytes(b"1")
    with pytest.raises(SystemExit):
        ss.copy_tree(other, tmp_path / "out3", mongo_data=True)


def test_verify_sums_finds_changed_and_missing_files(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "a.py").write_text("print(1)\n", encoding="utf-8")
    (tmp_path / "VERSION").write_text("1.5.0\n", encoding="utf-8")
    lines = [f"{ss.sha256_file(p)}  {p.relative_to(tmp_path).as_posix()}" for p in sorted(tmp_path.rglob("*")) if p.is_file()]
    (tmp_path / "SHA256SUMS.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (tmp_path / "app" / "a.cpython-312.pyc").write_bytes(b"compiled")   # made by the installer: fine
    assert ss.verify_sums(tmp_path)["ok"]
    (tmp_path / "app" / "a.py").write_text("print(2)\n", encoding="utf-8")
    (tmp_path / "VERSION").unlink()
    res = ss.verify_sums(tmp_path)
    assert not res["ok"] and res["changed"] == ["app/a.py"] and res["missing"] == ["VERSION"]


class _Admin:
    def __init__(self, answers):
        self.answers = list(answers)

    def command(self, name):
        item = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(item, Exception):
            raise item
        return item


class _Client:
    def __init__(self, answers):
        self.admin = _Admin(answers)
        self.closed = False

    def close(self):
        self.closed = True


def test_launcher_waits_until_the_database_accepts_writes(monkeypatch):
    import run
    from pymongo.errors import ServerSelectionTimeoutError

    monkeypatch.setattr(threading.Event, "wait", lambda self, t=None: self.is_set())   # no real sleeping
    client = _Client([ServerSelectionTimeoutError("connection refused"), {"isWritablePrimary": False},
                      {"isWritablePrimary": True}])
    assert run.wait_for_database("mongodb://127.0.0.1:27017/?replicaSet=rs0", 60, threading.Event(), lambda: client)
    assert client.closed


def test_launcher_gives_up_or_stops(monkeypatch):
    import run
    from pymongo.errors import ServerSelectionTimeoutError

    monkeypatch.setattr(threading.Event, "wait", lambda self, t=None: self.is_set())
    down = _Client([ServerSelectionTimeoutError("connection refused")])
    assert not run.wait_for_database("mongodb://db", 0, threading.Event(), lambda: down)
    stop = threading.Event()
    stop.set()
    assert not run.wait_for_database("mongodb://db", 60, stop, lambda: _Client([{"isWritablePrimary": False}]))
    assert run.wait_for_database("mongomock://test", 1, threading.Event())
