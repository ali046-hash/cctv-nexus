"""Licensing and backup-file import."""
import gzip
import sys
from pathlib import Path

import jwt
import pytest
from bson import json_util
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import server

sys.path.insert(0, str(Path(server.__file__).parent / "tools"))
import license_issuer  # noqa: E402


@pytest.fixture()
def signing_key(tmp_path):
    license_issuer.keygen(tmp_path)
    mgr = server.license_manager
    saved = (mgr.public_key, mgr.enforce, mgr.state)
    mgr.public_key = (tmp_path / "license_public.pem").read_text()
    yield tmp_path / "license_private.pem"
    mgr.public_key, mgr.enforce, mgr.state = saved


def test_license_off_by_default(client, admin):
    st = client.get("/api/license", headers=admin).json()
    assert st["status"] == "unlicensed" and st["enforced"] is False
    assert server.license_manager.has_feature("dealer") is True


def test_license_status_is_admin_only(client, make_user):
    hdr, _ = make_user("licuser")
    assert client.get("/api/license", headers=hdr).status_code == 403


def test_license_install_and_features(client, admin, signing_key):
    token = license_issuer.issue(signing_key, "Test Casino", 30, "incidents,dealer", 50)
    st = client.put("/api/license", headers=admin, json={"token": token}).json()
    assert st["status"] == "valid" and st["customer"] == "Test Casino"
    assert st["features"] == ["incidents", "dealer"] and st["max_users"] == 50
    mgr = server.license_manager
    mgr.enforce = True
    assert mgr.has_feature("dealer") is True
    assert mgr.has_feature("manager") is False


def test_license_rejects_forged_and_expired(client, admin, signing_key, tmp_path):
    other = Ed25519PrivateKey.generate()
    forged = jwt.encode({"iss": "cctv-nexus", "sub": "X", "iat": 1}, other, algorithm="EdDSA")
    r = client.put("/api/license", headers=admin, json={"token": forged})
    assert r.status_code == 400
    key = serialization.load_pem_private_key(signing_key.read_bytes(), password=None)
    expired = jwt.encode({"iss": "cctv-nexus", "sub": "X", "iat": 1, "exp": 2}, key, algorithm="EdDSA")
    assert server.license_manager.verify(expired).status == "expired"
    wrong_product = jwt.encode({"iss": "other", "sub": "X", "iat": 1}, key, algorithm="EdDSA")
    assert server.license_manager.verify(wrong_product).status == "invalid"


def test_license_user_limit(client, admin, signing_key):
    mgr = server.license_manager
    users = len(client.get("/api/auth/users", headers=admin).json())
    token = license_issuer.issue(signing_key, "Small", 30, "*", users)
    assert client.put("/api/license", headers=admin, json={"token": token}).status_code == 200
    mgr.enforce = True
    r = client.post("/api/auth/register", headers=admin, json={"username": "fazla", "password": "Gecici2026x"})
    assert r.status_code == 402


def _gz(obj) -> bytes:
    return gzip.compress(json_util.dumps(obj).encode())


def test_backup_import_registers_without_restoring(client, admin):
    before = client.get("/api/incidents", headers=admin).json()
    dump = {"users": [], "incidents": [{"id": "x1", "subject": "Imported only"}]}
    r = client.post("/api/backups/import", headers=admin,
                    files={"file": ("eski_sunucu.json.gz", _gz(dump), "application/gzip")})
    assert r.status_code == 200, r.text
    rec = r.json()
    assert rec["kinds"] == ["imported"] and rec["counts"] == {"users": 0, "incidents": 1}
    # importing must not touch live data
    assert client.get("/api/incidents", headers=admin).json() == before
    ids = [b["id"] for b in client.get("/api/backups", headers=admin).json()]
    assert rec["id"] in ids
    dl = client.get(f"/api/backups/{rec['id']}/download", headers=admin)
    assert json_util.loads(gzip.decompress(dl.content).decode()) == dump


def test_backup_import_rejects_bad_files(client, admin, make_user):
    for name, data in (("a.json.gz", b"not gzip"), ("b.json.gz", _gz([1, 2])), ("c.json.gz", _gz({"incidents": []}))):
        r = client.post("/api/backups/import", headers=admin, files={"file": (name, data, "application/gzip")})
        assert r.status_code == 400, name
    hdr, _ = make_user("importer")
    r = client.post("/api/backups/import", headers=hdr, files={"file": ("x.json.gz", _gz({"users": []}), "application/gzip")})
    assert r.status_code == 403
