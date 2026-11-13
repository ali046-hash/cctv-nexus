"""Server-side sessions: ending them, password changes, admin login audit (in-memory database)."""
import asyncio
import json
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from starlette.websockets import WebSocketDisconnect

import realtime
import server
import sessions
from conftest import ADMIN_PASSWORD, TEMP_PASSWORD, _first_login

CHROME = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
EDGE = CHROME + " Edg/131.0.0.0"


def run(coro_factory):
    async def _go():
        return await coro_factory()
    return asyncio.run(_go())


def _login(client, username, password, ua=CHROME):
    r = client.post("/api/auth/login", json={"username": username, "password": password}, headers={"User-Agent": ua})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _sid(hdr):
    return jwt.decode(hdr["Authorization"][7:], options={"verify_signature": False})["sid"]


def _me(client, hdr):
    return client.get("/api/auth/me", headers=hdr).status_code


def _new_admin(client, admin, name):
    r = client.post("/api/auth/register", headers=admin, json={"username": name, "password": TEMP_PASSWORD, "role": "admin"})
    assert r.status_code == 200, r.text
    hdr = _first_login(client, name, TEMP_PASSWORD, "Yonetici2026x")
    return hdr, r.json()["id"]


def test_login_opens_a_server_side_session_with_ip_and_browser(client, make_user):
    _, uid = make_user("oturum_kullanici")
    hdr = _login(client, "oturum_kullanici", "secret123", ua=EDGE)
    s = run(lambda: server.db.sessions.find_one({"sid": _sid(hdr)}))
    assert s["user_id"] == uid and s["ip"] and s["browser"] == "Edge 131 · Windows" and s["revoked_at"] is None
    assert _me(client, hdr) == 200


def test_tokens_without_a_session_are_refused(client, admin):
    """Tokens issued before server-side sessions existed (no sid): a new login is needed."""
    payload = jwt.decode(admin["Authorization"][7:], options={"verify_signature": False})
    payload.pop("sid")
    old = jwt.encode(payload, server.JWT_SECRET, algorithm=server.JWT_ALG)
    assert _me(client, {"Authorization": f"Bearer {old}"}) == 401
    payload["sid"] = "0" * 32  # a session that never existed
    assert _me(client, {"Authorization": f"Bearer {jwt.encode(payload, server.JWT_SECRET, algorithm=server.JWT_ALG)}"}) == 401


def test_logout_ends_the_session(client, make_user):
    make_user("cikis_kullanici")
    hdr = _login(client, "cikis_kullanici", "secret123")
    assert client.post("/api/auth/logout", headers=hdr).status_code == 200
    assert _me(client, hdr) == 401


def test_password_change_ends_every_old_session_on_every_pc(client, admin):
    pc1, uid = _new_admin(client, admin, "sifre_degisen_admin")
    pc2 = _login(client, "sifre_degisen_admin", "Yonetici2026x", ua=EDGE)  # same account, another PC
    assert _me(client, pc1) == 200 and _me(client, pc2) == 200
    r = client.post("/api/auth/change-password", headers=pc1,
                    json={"current_password": "Yonetici2026x", "new_password": "Baskasi2026z"})
    assert r.status_code == 200
    new = {"Authorization": f"Bearer {r.json()['token']}"}
    assert _me(client, pc1) == 401 and _me(client, pc2) == 401  # no waiting: ended at once
    assert _me(client, new) == 200
    assert client.post("/api/auth/login", json={"username": "sifre_degisen_admin", "password": "Yonetici2026x"}).status_code == 401
    entry = run(lambda: server.db.audit_logs.find_one({"entity": "user", "entity_id": uid, "label": {"$regex": "şifre"}},
                                                      sort=[("seq", -1)]))
    assert entry["ended_sessions"] == 2 and entry["sid"] == _sid(pc1)  # pc1 and pc2 (the first-login one had ended)


def test_admin_ends_all_sessions_of_another_account(client, admin, make_user):
    hdr, uid = make_user("oturumu_kapatilan")
    other_pc = _login(client, "oturumu_kapatilan", "secret123")
    listed = client.get(f"/api/auth/users/{uid}/sessions", headers=admin).json()
    assert len(listed) == 2 and all(s["ip"] and s["browser"] for s in listed)
    r = client.post(f"/api/auth/users/{uid}/revoke-sessions", headers=admin)
    assert r.status_code == 200 and r.json()["revoked"] == 2
    assert _me(client, hdr) == 401 and _me(client, other_pc) == 401
    assert client.get(f"/api/auth/users/{uid}/sessions", headers=admin).json() == []
    assert _me(client, _login(client, "oturumu_kapatilan", "secret123")) == 200  # can log in again
    user_hdr, _ = make_user("yetkisiz_kapatma")
    assert client.post(f"/api/auth/users/{uid}/revoke-sessions", headers=user_hdr).status_code == 403


def test_admin_ending_own_sessions_keeps_the_current_one(client, admin):
    here, uid = _new_admin(client, admin, "kendi_oturumu")
    elsewhere = _login(client, "kendi_oturumu", "Yonetici2026x")
    r = client.post(f"/api/auth/users/{uid}/revoke-sessions", headers=here)
    assert r.json() == {"ok": True, "revoked": 1, "kept_current": True}
    assert _me(client, here) == 200 and _me(client, elsewhere) == 401


def test_admin_password_reset_ends_that_users_sessions(client, admin, make_user):
    hdr, uid = make_user("sifresi_sifirlanan")
    assert client.put(f"/api/auth/users/{uid}/password", headers=admin, json={"new_password": "Sifirla2026k"}).status_code == 200
    assert _me(client, hdr) == 401


def test_deleted_users_sessions_end(client, admin, make_user):
    hdr, uid = make_user("silinen_oturum")
    assert client.delete(f"/api/auth/users/{uid}", headers=admin).status_code == 200
    assert _me(client, hdr) == 401
    assert run(lambda: server.db.sessions.count_documents({"user_id": uid, "revoked_at": None})) == 0


def test_admin_logins_are_in_the_audit_trail_with_ip_browser_and_session(client, admin, make_user):
    hdr, uid = _new_admin(client, admin, "denetlenen_admin")
    bad = client.post("/api/auth/login", json={"username": "denetlenen_admin", "password": "yanlis-sifre1"}, headers={"User-Agent": EDGE})
    assert bad.status_code == 401
    good = _login(client, "denetlenen_admin", "Yonetici2026x", ua=EDGE)
    rows = run(lambda: server.db.audit_logs.find({"entity": "auth", "entity_id": uid}).sort("seq", 1).to_list(None))
    failed = next(r for r in rows if r["action"] == "login-failed")
    assert failed["ip"] and failed["browser"] == "Edge 131 · Windows" and "sid" not in failed
    login = [r for r in rows if r["action"] == "login"][-1]
    assert login["sid"] == _sid(good) and login["ip"] and login["ua"] == EDGE and login["login_at"]
    assert login["username"] == "denetlenen_admin" and login["at"]
    # a regular user's login is recorded in its session, not in the audit trail
    make_user("normal_giris")
    assert run(lambda: server.db.audit_logs.count_documents({"entity": "auth", "username": "normal_giris"})) == 0
    assert client.get("/api/audit-logs/verify", headers=admin).json()["ok"] is True


def test_five_wrong_admin_passwords_lock_and_are_audited(client, admin):
    _, uid = _new_admin(client, admin, "kilitlenen_admin")
    for _ in range(5):
        client.post("/api/auth/login", json={"username": "kilitlenen_admin", "password": "yanlis-sifre1"})
    assert client.post("/api/auth/login", json={"username": "kilitlenen_admin", "password": "Yonetici2026x"}).status_code == 429
    actions = [r["action"] for r in run(lambda: server.db.audit_logs.find({"entity_id": uid, "entity": "auth"}).sort("seq", 1).to_list(None))]
    assert actions.count("login-failed") == 4 and actions.count("login-locked") == 1


def test_every_change_records_the_session_that_made_it(client, admin):
    r = client.post("/api/incidents", headers=admin, json={"date": "2026-11-11", "subject": "Oturum izi"})
    entry = run(lambda: server.db.audit_logs.find_one({"entity": "incident", "entity_id": r.json()["id"]}))
    assert entry["sid"] == _sid(admin) and entry["ip"]


def test_live_cash_count_connection_closes_when_the_session_ends_even_while_busy(client, admin, make_user, monkeypatch):
    hdr, uid = make_user("canli_kasa", modules=["cashcount"])
    doc = client.post("/api/cashcounts", headers=admin, json={"date": "2026-11-11"}).json()
    monkeypatch.setattr(realtime, "REVALIDATE_SEC", 0.2)
    with client.websocket_connect(f"/api/ws/cashcount/{doc['id']}") as ws:
        ws.send_text(json.dumps({"type": "auth", "token": hdr["Authorization"][7:]}))
        assert json.loads(ws.receive_text())["type"] == "snapshot"
        client.post(f"/api/auth/users/{uid}/revoke-sessions", headers=admin)
        with pytest.raises(WebSocketDisconnect) as err:
            for _ in range(200):  # keeps editing; the check still runs
                ws.send_text(json.dumps({"type": "focus", "key": "AR-1"}))
                ws.receive_text()
        assert err.value.code == 4401


def test_expired_sessions_are_refused(client, make_user):
    hdr, uid = make_user("suresi_dolan")
    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    run(lambda: server.db.sessions.update_one({"sid": _sid(hdr)}, {"$set": {"expires_at": past}}))
    assert _me(client, hdr) == 401


def test_restore_does_not_bring_back_old_passwords_or_sessions(client, admin, make_user):
    hdr, uid = make_user("geri_yukleme_sifre")
    bid = client.post("/api/backups", headers=admin).json()["id"]
    assert "sessions" in server.backup.SKIP_COLLECTIONS  # never in an in-app backup, never restored
    rec = run(lambda: server.db.backups.find_one({"id": bid}))
    assert "sessions" not in rec["counts"]
    r = client.post("/api/auth/change-password", headers=hdr, json={"current_password": "secret123", "new_password": "Sonraki2026p"})
    new = {"Authorization": f"Bearer {r.json()['token']}"}
    restored = client.post(f"/api/backups/{bid}/restore", headers=admin)
    assert restored.status_code == 200, restored.text
    assert restored.json()["kept_current_passwords"] >= 1
    assert client.post("/api/auth/login", json={"username": "geri_yukleme_sifre", "password": "secret123"}).status_code == 401
    assert _me(client, _login(client, "geri_yukleme_sifre", "Sonraki2026p")) == 200
    assert _me(client, hdr) == 401  # the session ended by the password change stays ended
    assert _me(client, new) == 200 and _me(client, admin) == 200  # open sessions are not touched


def test_browser_names_are_readable():
    assert sessions.browser_name(CHROME) == "Chrome 131 · Windows"
    assert sessions.browser_name("Mozilla/5.0 (X11; Linux x86_64; rv:132.0) Gecko/20100101 Firefox/132.0") == "Firefox 132 · Linux"
    assert sessions.browser_name("python-requests/2.32.3") == "Python betiği 2"
    assert sessions.browser_name("") == "bilinmiyor"
