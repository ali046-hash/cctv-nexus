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

from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402


@pytest.fixture(scope="session")
def client():
    with TestClient(server.app) as c:
        yield c


def _login(client, username, password, ip="testclient"):
    return client.post("/api/auth/login", json={"username": username, "password": password})


@pytest.fixture(scope="session")
def admin(client):
    r = _login(client, "admin", "admin123")
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="session")
def make_user(client, admin):
    def _make(username, modules=None, role="user", password="secret123"):
        r = client.post("/api/auth/register", headers=admin,
                        json={"username": username, "password": password, "name": username.title(), "role": role})
        assert r.status_code == 200, r.text
        uid = r.json()["id"]
        if modules is not None:
            r = client.put(f"/api/auth/users/{uid}/modules", headers=admin, json={"modules": modules})
            assert r.status_code == 200, r.text
        r = _login(client, username, password)
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['token']}"}, uid
    return _make
