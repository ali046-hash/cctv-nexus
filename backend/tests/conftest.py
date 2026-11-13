import os
import sys
import tempfile
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

# Isolated, in-memory environment — never touches a real database or storage folder.
os.environ["MONGO_URL"] = "mongomock://test"
os.environ["DB_NAME"] = "cctv_nexus_test"
os.environ["JWT_SECRET"] = "test-secret-not-for-production-0123456789"
os.environ["ADMIN_USERNAME"] = "admin"
os.environ["ADMIN_PASSWORD"] = "admin123"
os.environ["STORAGE_DIR"] = tempfile.mkdtemp(prefix="cctv_storage_")
os.environ.pop("RESEND_API_KEY", None)
# Name policy off in tests: the real key stays in .env and is never loaded here
os.environ["NAME_PSEUDONYM_KEY"] = ""
os.environ["NAME_TABLE_PATH"] = str(Path(tempfile.gettempdir()) / "cctv-no-name-table.json")
os.environ.pop("BACKUP_MIRROR_DIR", None)
# run.py loads CCTV_ENV_FILE (else backend/.env) when imported: point it at a file that does not exist
os.environ["CCTV_ENV_FILE"] = str(Path(tempfile.gettempdir()) / "cctv-no-env-file-for-tests.env")

# Minimal stand-in for the compiled web UI
_ui = Path(tempfile.mkdtemp(prefix="cctv_ui_"))
(_ui / "static" / "js").mkdir(parents=True)
(_ui / "index.html").write_text("<!doctype html><div id=root></div>", encoding="utf-8")
(_ui / "static" / "js" / "main.abc123.js").write_text("console.log(1)", encoding="utf-8")
(_ui / "banners").mkdir()
(_ui / "banners" / "cctv.jpg").write_bytes(b"\xff\xd8\xff")
os.environ["FRONTEND_DIR"] = str(_ui)

from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402


@pytest.fixture(scope="session")
def client():
    with TestClient(server.app) as c:
        yield c


def _login(client, username, password, ip="testclient"):
    return client.post("/api/auth/login", json={"username": username, "password": password})


ADMIN_PASSWORD = "Kontrol2026x"
TEMP_PASSWORD = "Gecici2026x"


def _first_login(client, username, password, new_password):
    """Logs in and completes the mandatory first password change."""
    r = _login(client, username, password)
    assert r.status_code == 200, r.text
    assert r.json()["must_change_password"] is True
    hdr = {"Authorization": f"Bearer {r.json()['token']}"}
    r = client.post("/api/auth/change-password", headers=hdr,
                    json={"current_password": password, "new_password": new_password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="session")
def admin(client):
    return _first_login(client, "admin", "admin123", ADMIN_PASSWORD)


@pytest.fixture(scope="session")
def make_user(client, admin):
    def _make(username, modules=None, role="user", password="secret123"):
        r = client.post("/api/auth/register", headers=admin,
                        json={"username": username, "password": TEMP_PASSWORD, "name": username.title(), "role": role})
        assert r.status_code == 200, r.text
        uid = r.json()["id"]
        if modules is not None:
            r = client.put(f"/api/auth/users/{uid}/modules", headers=admin, json={"modules": modules})
            assert r.status_code == 200, r.text
        return _first_login(client, username, TEMP_PASSWORD, password), uid
    return _make
