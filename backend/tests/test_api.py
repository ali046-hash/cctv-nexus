"""End-to-end API tests for every module (in-memory database)."""
import base64
import gzip
import json

PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def is_pdf(r):
    return r.status_code == 200 and r.headers["content-type"] == "application/pdf" and r.content[:4] == b"%PDF"


# ---------------- Auth / users ----------------

def test_health(client):
    assert client.get("/api/").json()["status"] == "ok"


def test_cors_allows_other_pcs_without_credentials(client):
    r = client.options("/api/auth/login", headers={
        "Origin": "http://192.168.1.25:3000", "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "authorization,content-type"})
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == "*"
    assert "access-control-allow-credentials" not in r.headers


def test_cookie_is_not_accepted_for_auth(client, admin):
    """Only the Authorization header authenticates, so forged cross-site requests carry nothing."""
    token = admin["Authorization"][7:]
    r = client.post("/api/auth/login", json={"username": "admin", "password": "Kontrol2026x"})
    assert "set-cookie" not in r.headers
    client.cookies.set("access_token", token)
    try:
        assert client.get("/api/auth/me").status_code == 401
    finally:
        client.cookies.clear()


def test_security_headers(client):
    r = client.get("/api/")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["referrer-policy"] == "no-referrer"


def test_forced_password_change_blocks_other_endpoints(client, admin):
    r = client.post("/api/auth/register", headers=admin,
                    json={"username": "yenipersonel", "password": "Gecici2026x", "name": "Yeni"})
    assert r.status_code == 200
    r = client.post("/api/auth/login", json={"username": "yenipersonel", "password": "Gecici2026x"})
    assert r.json()["must_change_password"] is True
    hdr = {"Authorization": f"Bearer {r.json()['token']}"}
    assert client.get("/api/auth/me", headers=hdr).json()["must_change_password"] is True
    assert client.get("/api/incidents", headers=hdr).status_code == 403
    r = client.post("/api/auth/change-password", headers=hdr,
                    json={"current_password": "Gecici2026x", "new_password": "Gecici2026x"})
    assert r.status_code == 400  # same as the current password
    r = client.post("/api/auth/change-password", headers=hdr,
                    json={"current_password": "Gecici2026x", "new_password": "Kamera2026y"})
    assert r.status_code == 200
    hdr = {"Authorization": f"Bearer {r.json()['token']}"}
    assert client.get("/api/auth/me", headers=hdr).json()["must_change_password"] is False
    assert client.get("/api/incidents", headers=hdr).status_code == 200


def test_password_policy(client, admin):
    users = client.get("/api/auth/users", headers=admin).json()
    uid = next(u["id"] for u in users if u["username"] == "yenipersonel")
    for weak in ("abc12", "abcdefgh", "12345678", "admin123", "Yenipersonel1"):
        r = client.put(f"/api/auth/users/{uid}/password", headers=admin, json={"new_password": weak})
        assert r.status_code == 400, weak
    for weak in ("kisa1", "sadeceharf"):
        r = client.post("/api/auth/register", headers=admin, json={"username": "zayif", "password": weak})
        assert r.status_code == 400, weak


def test_unauthenticated_is_rejected(client):
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/incidents").status_code == 401


def test_login_and_me(client, admin):
    me = client.get("/api/auth/me", headers=admin).json()
    assert me["username"] == "admin" and me["role"] == "admin"
    assert "password_hash" not in me
    assert "manager" in me["modules"] and "dealer" in me["modules"]


def test_wrong_password_and_lockout(client, make_user):
    make_user("lockme")
    for _ in range(5):
        assert client.post("/api/auth/login", json={"username": "lockme", "password": "bad"}).status_code == 401
    r = client.post("/api/auth/login", json={"username": "lockme", "password": "secret123"})
    assert r.status_code == 429


def test_admin_reset_clears_lockout(client, admin):
    users = client.get("/api/auth/users", headers=admin).json()
    uid = next(u["id"] for u in users if u["username"] == "lockme")
    assert client.put(f"/api/auth/users/{uid}/password", headers=admin, json={"new_password": "newpass1"}).status_code == 200
    r = client.post("/api/auth/login", json={"username": "lockme", "password": "newpass1"})
    assert r.status_code == 200
    assert r.json()["must_change_password"] is True  # temporary password from the admin


def test_change_password_revokes_old_token(client, make_user):
    hdr, _ = make_user("pwuser")
    r = client.post("/api/auth/change-password", headers=hdr, json={"current_password": "wrong", "new_password": "abcdef12"})
    assert r.status_code == 400
    import time
    time.sleep(1.1)  # token iat has 1s resolution
    r = client.post("/api/auth/change-password", headers=hdr, json={"current_password": "secret123", "new_password": "abcdef12"})
    assert r.status_code == 200
    assert client.get("/api/auth/me", headers=hdr).status_code == 401
    new_hdr = {"Authorization": f"Bearer {r.json()['token']}"}
    assert client.get("/api/auth/me", headers=new_hdr).status_code == 200


def test_register_validation_and_admin_only(client, admin, make_user):
    hdr, _ = make_user("plainuser")
    assert client.post("/api/auth/register", headers=hdr, json={"username": "x", "password": "Gecici2026x"}).status_code == 403
    assert client.post("/api/auth/register", headers=admin, json={"username": "has space", "password": "Gecici2026x"}).status_code == 400
    assert client.post("/api/auth/register", headers=admin, json={"username": "plainuser", "password": "Gecici2026x"}).status_code == 400
    assert client.get("/api/auth/users", headers=hdr).status_code == 403


def test_module_permissions(client, make_user):
    hdr, _ = make_user("tiponly", modules=["tipcount"])
    assert client.get("/api/tipcounts", headers=hdr).status_code == 200
    for path in ("/api/incidents", "/api/cashcounts", "/api/blacklist", "/api/logs",
                 "/api/visitors?month=2026-11", "/api/dealer-evals", "/api/manager-shifts/2026-11"):
        assert client.get(path, headers=hdr).status_code == 403, path


def test_users_cannot_delete_records(client, admin, make_user):
    hdr, _ = make_user("nodelete")
    rid = client.post("/api/tipcounts", headers=admin, json={"date": "2026-11-02", "items": []}).json()["id"]
    assert client.delete(f"/api/tipcounts/{rid}", headers=hdr).status_code == 403
    assert client.delete(f"/api/tipcounts/{rid}", headers=admin).status_code == 200


# ---------------- Lookups ----------------

def test_lookups_and_custom_lists(client, admin):
    lk = client.get("/api/lookups", headers=admin).json()
    for key in ("subjects", "managers", "dealers", "games", "floats", "team_members"):
        assert key in lk
    r = client.post("/api/lookups/managers", headers=admin, json={"value": "TEST MANAGER"})
    assert r.status_code == 200 and "TEST MANAGER" in r.json()["items"]
    assert client.post("/api/lookups/managers", headers=admin, json={"value": "TEST MANAGER"}).status_code == 400
    assert client.post("/api/lookups/unknown", headers=admin, json={"value": "x"}).status_code == 400
    r = client.delete("/api/lookups/managers/TEST MANAGER", headers=admin)
    assert "TEST MANAGER" not in r.json()["items"]


def test_team_members(client, admin):
    r = client.post("/api/team-members", headers=admin, json={"name": "ZZ Tester"})
    assert r.status_code == 200 and "ZZ Tester" in r.json()["team_members"]
    assert client.delete("/api/team-members/ZZ Tester", headers=admin).status_code == 200


# ---------------- Incidents ----------------

def test_incident_lifecycle(client, admin):
    base = {"location": "Casino", "date": "2026-10-05", "time": "21:30", "subject": "Test", "value": 150,
            "parties": [{"role": "Guest", "name": "John"}], "explanation": "Şüpheli işlem", "team_member": "AB"}
    a = client.post("/api/incidents", headers=admin, json=base).json()
    b = client.post("/api/incidents", headers=admin, json={**base, "date": "2026-10-06"}).json()
    assert b["report_no"] == a["report_no"] + 1
    rows = client.get("/api/incidents?month=2026-10", headers=admin).json()
    assert {a["id"], b["id"]} <= {r["id"] for r in rows}
    assert any(m["month"] == "2026-10" for m in client.get("/api/incidents/months", headers=admin).json())
    upd = client.put(f"/api/incidents/{a['id']}", headers=admin, json={**base, "value": 999}).json()
    assert upd["value"] == 999
    assert is_pdf(client.get(f"/api/incidents/{a['id']}/excel", headers=admin))
    assert is_pdf(client.get("/api/incidents/monthly-excel?month=2026-10", headers=admin))
    assert client.delete(f"/api/incidents/{b['id']}", headers=admin).status_code == 200
    assert client.get(f"/api/incidents/{b['id']}", headers=admin).status_code == 404


def test_undated_incident_is_listed_under_its_month(client, admin):
    from datetime import datetime, timezone
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    rid = client.post("/api/incidents", headers=admin, json={"subject": "no date"}).json()["id"]
    assert rid in {r["id"] for r in client.get(f"/api/incidents?month={month}", headers=admin).json()}


def test_incident_stats_admin_only(client, admin, make_user):
    hdr, _ = make_user("statsuser")
    assert client.get("/api/stats/incidents?year=2026", headers=hdr).status_code == 403
    r = client.get("/api/stats/incidents?year=2026&month=2026-10", headers=admin)
    assert r.status_code == 200
    assert client.get("/api/stats/incidents?year=20x6", headers=admin).status_code == 400
    assert is_pdf(client.get("/api/stats/incidents/pdf?year=2026", headers=admin))
    assert "2026" in client.get("/api/stats/incidents/years", headers=admin).json()


# ---------------- Cash / tip / visitors ----------------

def test_cashcount_lifecycle(client, admin):
    body = {"date": "2026-10-29", "rates": {"try": 40, "eur": 1.1, "gbp": 1.3}, "slot_drop": 1000, "slot_result": -200,
            "tables": [{"game_code": "AR", "table_no": 1, "plaque": {"100": 5}, "cash_usd": {"100": 3}}]}
    doc = client.post("/api/cashcounts", headers=admin, json=body).json()
    lite = client.get("/api/cashcounts?month=2026-10", headers=admin).json()
    assert all("tables" not in r for r in lite)
    full = client.get("/api/cashcounts?month=2026-10&full=true", headers=admin).json()
    assert any(r["id"] == doc["id"] and r["tables"] for r in full)
    assert client.put(f"/api/cashcounts/{doc['id']}", headers=admin, json={**body, "notes": "ok"}).json()["notes"] == "ok"
    assert is_pdf(client.get(f"/api/cashcounts/{doc['id']}/excel", headers=admin))
    assert is_pdf(client.get("/api/cashcounts/monthly-excel?month=2026-10", headers=admin))


def test_cashcount_live_websocket(client, admin):
    doc = client.post("/api/cashcounts", headers=admin, json={"date": "2026-10-30"}).json()
    token = admin["Authorization"][7:]
    with client.websocket_connect(f"/api/ws/cashcount/{doc['id']}") as ws:
        ws.send_text(json.dumps({"type": "auth", "token": token}))  # the token is never in the URL
        snap = json.loads(ws.receive_text())
        assert snap["type"] == "snapshot"
        ws.send_text(json.dumps({"type": "ops", "ops": [{"key": "BJ-2", "field": "plaque", "sub": "25", "value": 4}]}))
        while True:
            msg = json.loads(ws.receive_text())
            if msg["type"] == "presence":
                break
    saved = client.get(f"/api/cashcounts/{doc['id']}", headers=admin).json()
    t = next(t for t in saved["tables"] if t["game_code"] == "BJ" and t["table_no"] == 2)
    assert t["plaque"]["25"] == 4


def test_tipcount_lifecycle(client, admin):
    doc = client.post("/api/tipcounts", headers=admin, json={"date": "2026-10-10", "rates": {"eur": 1.1},
                                                             "items": [{"name": "Box 1", "usd": 10, "eur": 5}]}).json()
    assert client.get(f"/api/tipcounts/{doc['id']}", headers=admin).json()["items"][0]["usd"] == 10
    assert is_pdf(client.get(f"/api/tipcounts/{doc['id']}/excel", headers=admin))
    assert is_pdf(client.get("/api/tipcounts/monthly-excel?month=2026-10", headers=admin))


def test_visitors(client, admin):
    assert client.put("/api/visitors/2026-10-15", headers=admin, json={"count": 900}).status_code == 200
    assert client.put("/api/visitors/2026-13-45", headers=admin, json={"count": 1}).status_code == 400
    assert client.put("/api/visitors/2026-10-15", headers=admin, json={"count": -1}).status_code == 422
    rows = client.get("/api/visitors?month=2026-10", headers=admin).json()
    assert {"date": "2026-10-15", "count": 900} in [{"date": r["date"], "count": r["count"]} for r in rows]
    assert client.post("/api/visitors/pdf", headers=admin, json={"month": "bad", "rows": []}).status_code == 400
    r = client.post("/api/visitors/pdf", headers=admin, json={
        "month": "2026-10", "rows": [{"date": "2026-10-15", "count": 900, "result": 1000, "avg": 1.11}],
        "summary": {"visitors": 900, "result": 1000, "avg": 1.11}})
    assert is_pdf(r)


# ---------------- Blacklist / CCTV log ----------------

def test_blacklist(client, admin):
    a = client.post("/api/blacklist", headers=admin, json={"date": "2026-10-01", "subject": "Hile",
                                                           "guests": [{"name": "Ayşe Öztürk", "guest_id": "G-77"}]}).json()
    b = client.post("/api/blacklist", headers=admin, json={"date": "2026-11-01", "subject": "Kavga"}).json()
    assert b["details_no"] == a["details_no"] + 1  # global numbering
    assert any(r["id"] == a["id"] for r in client.get("/api/blacklist/search?q=G-77", headers=admin).json())
    assert client.get("/api/blacklist/search?q=a", headers=admin).json() == []
    assert is_pdf(client.get(f"/api/blacklist/{a['id']}/pdf", headers=admin))
    assert client.put(f"/api/blacklist/{a['id']}", headers=admin, json={"date": "2026-10-01", "karar": "Giriş yasak"}).json()["karar"] == "Giriş yasak"


def test_cctv_log_ownership(client, admin, make_user):
    hdr, _ = make_user("logger1")
    other, _ = make_user("logger2")
    log = client.post("/api/logs", headers=hdr, json={"date": "2026-10-02", "message": "Kamera 4 arıza", "category": "hotel"}).json()
    assert client.put(f"/api/logs/{log['id']}", headers=other, json={"message": "x"}).status_code == 403
    assert client.put(f"/api/logs/{log['id']}", headers=hdr, json={"message": "Kamera 4 düzeldi", "category": "hotel"}).status_code == 200
    rows = client.get("/api/logs?category=hotel&q=düzeldi", headers=admin).json()
    assert [r["id"] for r in rows] == [log["id"]]
    assert client.delete(f"/api/logs/{log['id']}", headers=other).status_code == 403
    assert client.delete(f"/api/logs/{log['id']}", headers=hdr).status_code == 200


# ---------------- Uploads / backups / email / audit ----------------

def test_uploads(client, admin, make_user):
    r = client.post("/api/uploads", headers=admin, files={"file": ("p.png", PNG_1PX, "image/png")})
    assert r.status_code == 200, r.text
    fid = r.json()["id"]
    assert client.post("/api/uploads", headers=admin, files={"file": ("x.exe", b"MZ", "application/octet-stream")}).status_code == 400
    got = client.get(f"/api/uploads/{fid}", headers=admin)
    assert got.status_code == 200 and got.content == PNG_1PX
    token = admin["Authorization"][7:]
    assert client.get(f"/api/uploads/{fid}?auth={token}").status_code == 401  # query token refused
    assert client.get(f"/api/uploads/{fid}").status_code == 401
    other, _ = make_user("uploader2")
    assert client.delete(f"/api/uploads/{fid}", headers=other).status_code == 403
    assert client.delete(f"/api/uploads/{fid}", headers=admin).status_code == 200
    assert client.get(f"/api/uploads/{fid}", headers=admin).status_code == 404


def test_backups(client, admin, make_user):
    hdr, _ = make_user("nobackup")
    assert client.get("/api/backups", headers=hdr).status_code == 403
    rec = client.post("/api/backups", headers=admin).json()
    assert rec["counts"]["users"] >= 1
    dl = client.get(f"/api/backups/{rec['id']}/download", headers=admin)
    dump = json.loads(gzip.decompress(dl.content))
    assert "incidents" in dump
    s = client.put("/api/backups/settings", headers=admin, json={"time": "06:30", "timezone": "Europe/Istanbul", "offset_hours": 0})
    assert s.status_code == 200 and s.json()["time"] == "06:30"
    assert client.put("/api/backups/settings", headers=admin, json={"time": "25:00", "timezone": "x"}).status_code == 400
    r = client.post(f"/api/backups/{rec['id']}/restore", headers=admin)
    assert r.status_code == 200 and r.json()["safety_backup"]
    assert client.get("/api/auth/me", headers=admin).status_code == 200


def test_email_disabled_without_key(client, admin):
    assert client.get("/api/email/config", headers=admin).json()["enabled"] is False
    r = client.post("/api/email/send", headers=admin, json={"to": ["a@example.com"], "subject": "s", "body": "b"})
    assert r.status_code == 503


def test_audit_log(client, admin, make_user):
    hdr, _ = make_user("noaudit")
    assert client.get("/api/audit-logs", headers=hdr).status_code == 403
    rows = client.get("/api/audit-logs?entity=incident", headers=admin).json()
    assert {"create", "update", "delete"} <= {r["action"] for r in rows}


# ---------------- Dealer Değerlendirme ----------------

def test_dealer_eval(client, admin):
    rows = [{"count": 7, "spins": 60, "start": "09:00", "end": "09:30"}, {"count": 5, "spins": 40, "start": "25:00", "end": "x"}]
    doc = client.post("/api/dealer-evals", headers=admin, json={
        "date": "2026-11-08", "dealer": "Ayşe Yılmaz", "evaluator": "ŞK", "games": {"blackjack": rows + [{}] * 30}}).json()
    bj = doc["games"]["blackjack"]
    assert len(bj) == 25  # capped like the Excel sheet
    assert bj[1]["start"] == "" and bj[1]["end"] == ""  # invalid times dropped
    assert set(doc["games"]) == {"blackjack", "card", "roulette"}
    assert any(r["id"] == doc["id"] for r in client.get("/api/dealer-evals?month=2026-11&dealer=ayşe", headers=admin).json())
    upd = client.put(f"/api/dealer-evals/{doc['id']}", headers=admin, json={**doc, "notes": "iyi"}).json()
    assert upd["notes"] == "iyi"
    assert is_pdf(client.get(f"/api/dealer-evals/{doc['id']}/pdf", headers=admin))
    assert client.delete(f"/api/dealer-evals/{doc['id']}", headers=admin).status_code == 200


def test_dealer_point_formula():
    import pdf_export as p
    assert round(p._dl_point({"count": 7, "spins": 60, "start": "09:00", "end": "09:30"}), 2) == 20.16
    assert p._dl_active({"start": "23:50", "end": "00:05"}) == 15
    assert p._dl_point({"count": 7, "spins": 60, "start": "", "end": ""}) == 0


# ---------------- Manager Takip ----------------

def test_manager_shifts(client, admin, make_user):
    doc = client.get("/api/manager-shifts/2026-12", headers=admin).json()
    assert doc["month"] == "2026-12" and doc["managers"] == []
    doc = client.post("/api/manager-shifts/2026-12/managers", headers=admin, json={"name": "  tolga   nalçacı "}).json()
    doc = client.post("/api/manager-shifts/2026-12/managers", headers=admin, json={"name": "UMUT COŞKUN"}).json()
    assert [m["name"] for m in doc["managers"]] == ["TOLGA NALÇACI", "UMUT COŞKUN"]
    assert client.post("/api/manager-shifts/2026-12/managers", headers=admin, json={"name": "Tolga Nalçacı"}).status_code == 400
    erdem, murat = doc["managers"]

    def cell(mid, day, tin, tout):
        return client.put("/api/manager-shifts/2026-12/cell", headers=admin,
                          json={"manager_id": mid, "day": day, "time_in": tin, "time_out": tout})

    assert cell(erdem["id"], 1, "20:00", "04:00").status_code == 200   # overnight
    assert cell(erdem["id"], 2, "10:00", "18:30").status_code == 200
    assert cell(erdem["id"], 32, "10:00", "11:00").status_code == 422
    assert cell(erdem["id"], 31, "1000", "11:00").status_code == 400
    assert cell("nope", 3, "10:00", "11:00").status_code == 404
    assert client.put("/api/manager-shifts/2026-02/cell", headers=admin,
                      json={"manager_id": erdem["id"], "day": 30, "time_in": "", "time_out": ""}).status_code in (400, 404)
    entries = client.get("/api/manager-shifts/2026-12", headers=admin).json()["entries"][erdem["id"]]
    assert entries["01"]["in"] == "20:00" and entries["02"]["out"] == "18:30"
    assert cell(erdem["id"], 2, "", "").status_code == 200  # clearing removes the day
    assert "02" not in client.get("/api/manager-shifts/2026-12", headers=admin).json()["entries"][erdem["id"]]

    doc = client.put("/api/manager-shifts/2026-12/order", headers=admin, json={"ids": [murat["id"], erdem["id"]]}).json()
    assert [m["name"] for m in doc["managers"]] == ["UMUT COŞKUN", "TOLGA NALÇACI"]
    assert is_pdf(client.get("/api/manager-shifts/2026-12/pdf", headers=admin))
    assert client.get("/api/manager-shifts/2026-13", headers=admin).status_code == 400

    # roster carries over to a new month, without the hours; looking at it or printing it saves nothing
    nxt = client.get("/api/manager-shifts/2027-01", headers=admin).json()
    assert [m["name"] for m in nxt["managers"]] == ["UMUT COŞKUN", "TOLGA NALÇACI"] and nxt["entries"] == {}
    assert nxt["saved"] is False
    assert client.get("/api/manager-shifts/2027-01", headers=admin).json()["managers"] == nxt["managers"]  # same ids
    assert is_pdf(client.get("/api/manager-shifts/2027-01/pdf", headers=admin))
    assert client.put("/api/manager-shifts/2027-01/order", headers=admin,
                      json={"ids": [m["id"] for m in nxt["managers"]]}).status_code == 200  # unchanged order
    first = nxt["managers"][0]["id"]
    assert client.put("/api/manager-shifts/2027-01/cell", headers=admin,
                      json={"manager_id": first, "day": 1, "time_in": "", "time_out": ""}).status_code == 200
    months = [m["month"] for m in client.get("/api/manager-shifts/months", headers=admin).json()]
    assert "2027-01" not in months and months[0] == "2026-12"
    # the first real change saves the month, with the ids that were shown
    assert client.put("/api/manager-shifts/2027-01/cell", headers=admin,
                      json={"manager_id": first, "day": 1, "time_in": "08:00", "time_out": "16:00"}).status_code == 200
    saved = client.get("/api/manager-shifts/2027-01", headers=admin).json()
    assert "saved" not in saved and saved["managers"] == nxt["managers"]
    assert saved["entries"][first]["01"]["in"] == "08:00"
    months = [m["month"] for m in client.get("/api/manager-shifts/months", headers=admin).json()]
    assert months[:2] == ["2027-01", "2026-12"]

    hdr, _ = make_user("mgruser")
    assert client.delete(f"/api/manager-shifts/2026-12/managers/{erdem['id']}", headers=hdr).status_code == 403
    doc = client.delete(f"/api/manager-shifts/2026-12/managers/{erdem['id']}", headers=admin).json()
    assert [m["name"] for m in doc["managers"]] == ["UMUT COŞKUN"] and erdem["id"] not in doc["entries"]


def test_shift_minutes_formula():
    import pdf_export as p
    assert p.shift_minutes({"in": "20:00", "out": "04:00"}) == 480
    assert p.shift_minutes({"in": "10:00", "out": "18:30"}) == 510
    assert p.shift_minutes({"in": "10:00", "out": ""}) == 0
