"""Access control, session and audit-trail security tests (in-memory database)."""
import asyncio
import json
import time

import pytest
from starlette.websockets import WebSocketDisconnect

import server

PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c636000020000050001e9fadcd80000000049454e44ae426082"
)


def run(factory):
    """Runs one database operation. `factory` returns a coroutine (the in-memory Motor client)."""
    async def _go():
        return await factory()
    return asyncio.run(_go())


def _upload(client, hdr, name="sahne.png"):
    r = client.post("/api/uploads", headers=hdr, files={"file": (name, PNG, "image/png")})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _incident_with_photo(client, admin, fid):
    body = {"date": "2026-10-20", "subject": "Fotoğraflı olay", "images": [fid]}
    r = client.post("/api/incidents", headers=admin, json=body)
    assert r.status_code == 200, r.text
    return r.json()["id"]


# ---------------- photo access follows the owning module ----------------

def test_user_without_owning_module_cannot_download_photo(client, admin, make_user):
    tip_only, _ = make_user("sadece_tip", modules=["tipcount"])
    fid = _upload(client, admin)
    _incident_with_photo(client, admin, fid)
    assert client.get(f"/api/uploads/{fid}", headers=tip_only).status_code == 403


def test_user_with_owning_module_can_download_photo(client, admin, make_user):
    inc_user, _ = make_user("olay_kullanicisi", modules=["incidents"])
    fid = _upload(client, admin)
    _incident_with_photo(client, admin, fid)
    r = client.get(f"/api/uploads/{fid}", headers=inc_user)
    assert r.status_code == 200 and r.content == PNG


def test_unattached_photo_is_visible_only_to_uploader_and_admin(client, admin, make_user):
    uploader, _ = make_user("yukleyen", modules=["incidents"])
    other, _ = make_user("diger", modules=["incidents"])
    fid = _upload(client, uploader)
    assert client.get(f"/api/uploads/{fid}", headers=uploader).status_code == 200
    assert client.get(f"/api/uploads/{fid}", headers=other).status_code == 403
    assert client.get(f"/api/uploads/{fid}", headers=admin).status_code == 200


def test_photo_token_in_query_is_refused(client, admin):
    fid = _upload(client, admin)
    token = admin["Authorization"][7:]
    assert client.get(f"/api/uploads/{fid}?auth={token}").status_code == 401


# ---------------- statistics need the incidents module ----------------

def test_incident_statistics_require_module(client, admin, make_user):
    tip_only, _ = make_user("istatistik_yok", modules=["tipcount"])
    assert client.get("/api/stats/incidents?year=2026", headers=tip_only).status_code == 403
    assert client.get("/api/stats/incidents?year=2026", headers=admin).status_code == 200


# ---------------- live Cash Count: token never in the URL, revoked sessions end ----------------

def test_websocket_rejects_wrong_or_missing_token(client, admin):
    doc = client.post("/api/cashcounts", headers=admin, json={"date": "2026-10-31"}).json()
    with client.websocket_connect(f"/api/ws/cashcount/{doc['id']}") as ws:
        ws.send_text(json.dumps({"type": "auth", "token": "bozuk"}))
        with pytest.raises(WebSocketDisconnect) as err:
            ws.receive_text()
        assert err.value.code == 4401
    with client.websocket_connect(f"/api/ws/cashcount/{doc['id']}") as ws:
        ws.send_text(json.dumps({"type": "ops", "ops": []}))  # no auth message first
        with pytest.raises(WebSocketDisconnect) as err:
            ws.receive_text()
        assert err.value.code == 4401


def test_websocket_refuses_token_issued_before_password_change(client, admin, make_user):
    hdr, uid = make_user("ws_sifre", modules=["cashcount"])
    old_token = hdr["Authorization"][7:]
    doc = client.post("/api/cashcounts", headers=admin, json={"date": "2026-10-31"}).json()
    time.sleep(1.1)  # token iat has 1 s resolution
    r = client.post("/api/auth/change-password", headers=hdr,
                    json={"current_password": "secret123", "new_password": "Yeniparola7"})
    assert r.status_code == 200
    with client.websocket_connect(f"/api/ws/cashcount/{doc['id']}") as ws:
        ws.send_text(json.dumps({"type": "auth", "token": old_token}))
        with pytest.raises(WebSocketDisconnect) as err:
            ws.receive_text()
        assert err.value.code == 4401


def test_websocket_refuses_user_without_cashcount_module(client, admin, make_user):
    hdr, _ = make_user("ws_modul_yok", modules=["tipcount"])
    doc = client.post("/api/cashcounts", headers=admin, json={"date": "2026-10-31"}).json()
    with client.websocket_connect(f"/api/ws/cashcount/{doc['id']}") as ws:
        ws.send_text(json.dumps({"type": "auth", "token": hdr["Authorization"][7:]}))
        with pytest.raises(WebSocketDisconnect) as err:
            ws.receive_text()
        assert err.value.code == 4401


# ---------------- audit trail: hash chain and restore ----------------

def test_audit_chain_is_intact_and_detects_tampering(client, admin):
    client.post("/api/incidents", headers=admin, json={"date": "2026-10-21", "subject": "Zincir 1"})
    client.post("/api/incidents", headers=admin, json={"date": "2026-10-21", "subject": "Zincir 2"})
    status = client.get("/api/audit-logs/verify", headers=admin).json()
    assert status["ok"] is True and status["checked"] >= 2

    entry = run(lambda: server.db.audit_logs.find_one({"seq": {"$exists": True}}, sort=[("seq", 1)]))
    original = entry["label"]
    run(lambda: server.db.audit_logs.update_one({"id": entry["id"]}, {"$set": {"label": "değiştirildi"}}))
    try:
        bad = client.get("/api/audit-logs/verify", headers=admin).json()
        assert bad["ok"] is False and bad["problem"] == "content" and bad["at_seq"] == entry["seq"]
    finally:
        run(lambda: server.db.audit_logs.update_one({"id": entry["id"]}, {"$set": {"label": original}}))
    assert client.get("/api/audit-logs/verify", headers=admin).json()["ok"] is True


def test_audit_chain_detects_deleted_entry(client, admin):
    client.post("/api/incidents", headers=admin, json={"date": "2026-10-22", "subject": "Silinen"})
    client.post("/api/incidents", headers=admin, json={"date": "2026-10-22", "subject": "Sonraki"})
    rows = run(lambda: server.db.audit_logs.find({"seq": {"$exists": True}}, {"_id": 0}).sort("seq", 1).to_list(None))
    victim = rows[-2]
    run(lambda: server.db.audit_logs.delete_one({"id": victim["id"]}))
    try:
        bad = client.get("/api/audit-logs/verify", headers=admin).json()
        assert bad["ok"] is False and bad["problem"] in ("sequence", "link")
    finally:
        run(lambda: server.db.audit_logs.insert_one(dict(victim)))
    assert client.get("/api/audit-logs/verify", headers=admin).json()["ok"] is True


def test_verify_is_admin_only(client, make_user):
    hdr, _ = make_user("denetci_degil")
    assert client.get("/api/audit-logs/verify", headers=hdr).status_code == 403


def test_restore_keeps_audit_trail_and_records_the_restore(client, admin):
    ids = lambda: {r["id"] for r in run(lambda: server.db.audit_logs.find({}, {"id": 1}).to_list(None))}
    before_ids = ids()
    bid = client.post("/api/backups", headers=admin).json()["id"]
    client.post("/api/incidents", headers=admin, json={"date": "2026-10-23", "subject": "Yedekten sonra"})
    after_backup = ids() - before_ids
    assert after_backup
    r = client.post(f"/api/backups/{bid}/restore", headers=admin)
    assert r.status_code == 200, r.text
    remaining = ids()
    assert after_backup <= remaining, "restore removed audit entries written after the backup"
    assert before_ids <= remaining, "restore removed older audit entries"
    actions = [x["action"] for x in run(lambda: server.db.audit_logs.find({"entity": "backup", "entity_id": bid}, {"action": 1}).to_list(None))]
    assert "restore-start" in actions and "restore" in actions
    assert client.get("/api/audit-logs/verify", headers=admin).json()["ok"] is True
