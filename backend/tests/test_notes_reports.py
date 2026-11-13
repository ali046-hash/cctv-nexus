"""Personal notes (Kendime Not), interface theme per user, list filters, PDF reports and report e-mail."""
import pytest

import mailer
import server


@pytest.fixture(scope="module")
def two_users(make_user):
    a, a_id = make_user("notlar_a", modules=["cctvlog", "incidents"])
    b, b_id = make_user("notlar_b", modules=["cctvlog"])
    c, c_id = make_user("notlar_c", modules=["incidents"])
    return {"a": a, "b": b, "c": c}


def test_notes_are_private_to_their_owner(client, admin, two_users):
    a, b = two_users["a"], two_users["b"]
    r = client.post("/api/notes", headers=a, json={"title": "Kamera 12 kontrol", "body": "Vardiya sonunda bak",
                                                    "importance": "high", "note_date": "2026-11-12", "note_time": "09:30"})
    assert r.status_code == 200, r.text
    note = r.json()
    assert "owner_id" not in note and note["importance"] == "high"
    nid = note["id"]
    assert [n["id"] for n in client.get("/api/notes", headers=a).json()] == [nid]
    # Another user, even an admin, neither sees nor reaches it
    assert client.get("/api/notes", headers=b).json() == []
    assert client.get("/api/notes", headers=admin).json() == []
    for h in (b, admin):
        assert client.put(f"/api/notes/{nid}", headers=h, json={"title": "x"}).status_code == 404
        assert client.patch(f"/api/notes/{nid}", headers=h, json={"pinned": True}).status_code == 404
        assert client.delete(f"/api/notes/{nid}", headers=h).status_code == 404
    # The audit trail says a personal note changed, not what it says
    entries = client.get("/api/audit-logs?entity=note", headers=admin).json()
    assert entries and all(e["label"] == "Kişisel not" for e in entries)
    assert "Kamera 12" not in str(entries)


def test_notes_edit_pin_search_filter_delete(client, two_users):
    a = two_users["a"]
    ids = []
    for title, imp, day in (("Lobi ışığı", "low", "2026-11-01"), ("Kasa farkı", "critical", "2026-11-10"),
                            ("Toplantı", "normal", "2026-10-20")):
        ids.append(client.post("/api/notes", headers=a, json={"title": title, "importance": imp, "note_date": day}).json()["id"])
    assert client.patch(f"/api/notes/{ids[2]}", headers=a, json={"pinned": True}).json()["pinned"] is True
    listed = client.get("/api/notes", headers=a).json()
    assert listed[0]["id"] == ids[2]                                        # pinned first
    assert [n["title"] for n in client.get("/api/notes?q=kasa", headers=a).json()] == ["Kasa farkı"]
    assert [n["title"] for n in client.get("/api/notes?importance=critical", headers=a).json()] == ["Kasa farkı"]
    in_range = client.get("/api/notes?date_from=2026-11-01&date_to=2026-11-05", headers=a).json()
    assert [n["title"] for n in in_range] == ["Lobi ışığı"]
    r = client.put(f"/api/notes/{ids[0]}", headers=a, json={"title": "Lobi ışığı değişti", "body": "yeni", "importance": "high"})
    assert r.json()["title"] == "Lobi ışığı değişti" and r.json()["note_date"] == "2026-11-01"
    assert client.delete(f"/api/notes/{ids[1]}", headers=a).json() == {"ok": True}
    assert client.get("/api/notes?q=kasa", headers=a).json() == []


def test_notes_need_the_cctv_log_module_and_valid_input(client, two_users):
    c = two_users["c"]
    assert client.get("/api/notes", headers=c).status_code == 403
    a = two_users["a"]
    assert client.post("/api/notes", headers=a, json={"title": "   "}).status_code == 422
    assert client.post("/api/notes", headers=a, json={"title": "x", "importance": "urgent"}).status_code == 422
    assert client.post("/api/notes", headers=a, json={"title": "x", "note_time": "25:00"}).status_code == 422


def test_theme_is_kept_per_user(client, two_users):
    a, b = two_users["a"], two_users["b"]
    assert client.get("/api/auth/me", headers=a).json()["theme"] == "light-pro"        # default: Açık
    assert client.put("/api/auth/preferences", headers=a, json={"theme": "night"}).json() == {"theme": "night"}
    assert client.get("/api/auth/me", headers=a).json()["theme"] == "night"
    assert client.get("/api/auth/me", headers=b).json()["theme"] == "light-pro"        # others unchanged
    assert client.put("/api/auth/preferences", headers=a, json={"theme": "rainbow"}).status_code == 400
    # the earlier dark themes are gone: not selectable, and an account that still has one gets Açık
    assert client.put("/api/auth/preferences", headers=a, json={"theme": "premium-dark"}).status_code == 400
    assert server.theme_of({"theme": "premium-dark"}) == "light-pro"
    assert server.theme_of({}) == "light-pro"
    r = client.post("/api/auth/login", json={"username": "notlar_a", "password": "secret123"})
    assert r.json()["theme"] == "night"


def test_list_filters_search_and_date_range(client, admin):
    for day, subject in (("2026-09-02", "Kavga lobi"), ("2026-09-15", "Kayıp eşya"), ("2026-10-01", "Kavga bar")):
        assert client.post("/api/incidents", headers=admin, json={"date": day, "subject": subject, "location": "Pit 1"}).status_code == 200
    rows = client.get("/api/incidents?date_from=2026-09-01&date_to=2026-09-30", headers=admin).json()
    assert sorted(r["subject"] for r in rows) == ["Kavga lobi", "Kayıp eşya"]
    rows = client.get("/api/incidents?q=kavga&date_from=2026-09-01&date_to=2026-10-31", headers=admin).json()
    assert sorted(r["subject"] for r in rows) == ["Kavga bar", "Kavga lobi"]
    rows = client.get("/api/incidents?month=2026-09&q=kayıp", headers=admin).json()
    assert [r["subject"] for r in rows] == ["Kayıp eşya"]
    assert client.get("/api/incidents?date_from=09/01/2026", headers=admin).status_code == 400
    assert client.get("/api/incidents?q=(.*)", headers=admin).status_code == 200                 # plain text, not a pattern


def test_report_pdf_respects_filters_and_permissions(client, admin, two_users):
    r = client.get("/api/reports/incidents/pdf?date_from=2026-09-01&date_to=2026-09-30&q=kavga", headers=admin)
    assert r.status_code == 200 and r.content[:4] == b"%PDF"
    assert r.headers["content-type"] == "application/pdf"
    # A user without the module gets nothing; admin-only reports stay admin-only
    b = two_users["b"]
    assert client.get("/api/reports/incidents/pdf", headers=b).status_code == 403
    assert client.get("/api/reports/audit/pdf", headers=b).status_code == 403
    assert client.get("/api/reports/users/pdf", headers=b).status_code == 403
    assert client.get("/api/reports/audit/pdf", headers=admin).status_code == 200
    assert client.get("/api/reports/nope/pdf", headers=admin).status_code == 404
    assert client.get("/api/reports/logs/pdf?category=casino", headers=b).status_code == 200
    assert client.get("/api/reports/logs/pdf?category=x", headers=b).status_code == 400
    assert client.get("/api/reports/manager-shifts/pdf", headers=admin).status_code == 400   # needs a month


def test_statistics_report_is_admin_only_and_needs_a_year(client, admin, two_users):
    r = client.get("/api/reports/incident-stats/pdf?year=2026", headers=admin)
    assert r.status_code == 200 and r.content[:4] == b"%PDF"
    assert client.get("/api/reports/incident-stats/pdf?year=2026&month=2026-09", headers=admin).status_code == 200
    assert client.get("/api/reports/incident-stats/pdf", headers=admin).status_code == 400
    assert client.get("/api/reports/incident-stats/pdf?year=26", headers=admin).status_code == 400
    assert client.get("/api/reports/incident-stats/pdf?year=2026", headers=two_users["a"]).status_code == 403


def test_users_report_date_range_keeps_whole_days(client, admin, monkeypatch):
    import list_reports
    seen = {}
    monkeypatch.setattr(list_reports, "table_pdf", lambda t, s, c, rows, m, tr: seen.update(rows=rows) or b"%PDF-fake")
    today = __import__("datetime").datetime.now(__import__("datetime").timezone.utc).strftime("%Y-%m-%d")
    assert client.get(f"/api/reports/users/pdf?date_from={today}&date_to={today}", headers=admin).status_code == 200
    assert seen["rows"] and all("password_hash" not in u for u in seen["rows"])   # created today, timestamps included


def test_health_reports_the_version(client):
    from version import VERSION
    assert client.get("/api/").json()["version"] == VERSION


def test_notes_report_holds_only_own_notes(client, two_users, monkeypatch):
    import list_reports
    seen = {}

    def fake_pdf(title, subtitle, columns, rows, made_by, truncated):
        seen["rows"] = rows
        return b"%PDF-fake"

    monkeypatch.setattr(list_reports, "table_pdf", fake_pdf)
    b = two_users["b"]
    client.post("/api/notes", headers=b, json={"title": "B notu"})
    assert client.get("/api/reports/notes/pdf", headers=b).status_code == 200
    assert [n["title"] for n in seen["rows"]] == ["B notu"]


def test_report_email(client, admin, two_users, monkeypatch):
    body = {"to": ["mudur@casino.local"], "subject": "Eylül incident raporu", "message": "Ekte.",
            "filters": {"date_from": "2026-09-01", "date_to": "2026-09-30"}}
    monkeypatch.delenv("SMTP_HOST", raising=False)
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    r = client.post("/api/reports/incidents/email", headers=admin, json=body)
    assert r.status_code == 503 and "SMTP_HOST" in r.json()["detail"]
    sent = {}

    def fake_send(to, subject, text, attachments=(), cc=()):
        sent.update(to=to, subject=subject, attachments=[(n, d[:4], m) for n, d, m in attachments])
        return "msg-1"

    monkeypatch.setenv("SMTP_HOST", "mail.casino.local")
    monkeypatch.setenv("SENDER_EMAIL", "cctv@casino.local")
    monkeypatch.setattr(mailer, "send", fake_send)
    r = client.post("/api/reports/incidents/email", headers=admin, json=body)
    assert r.status_code == 200, r.text
    assert sent["to"] == ["mudur@casino.local"] and sent["attachments"][0][1] == b"%PDF"
    assert sent["attachments"][0][0].startswith("incidents_")
    # No module, no e-mail either
    assert client.post("/api/reports/incidents/email", headers=two_users["b"], json=body).status_code == 403
    assert client.post("/api/reports/incidents/email", headers=admin, json={**body, "to": ["not-an-address"]}).status_code == 422
    assert client.get("/api/email/config", headers=admin).json()["transport"] == "smtp"


def test_smtp_message_carries_the_pdf(monkeypatch):
    sent = {}

    class FakeSMTP:
        def __init__(self, host, port, timeout=None):
            sent["server"] = (host, port)

        def starttls(self, context=None):
            sent["tls"] = True

        def login(self, user, pw):
            sent["login"] = user

        def send_message(self, msg):
            sent["msg"] = msg

        def quit(self):
            pass

    monkeypatch.setenv("SMTP_HOST", "mail.casino.local")
    monkeypatch.setenv("SMTP_PORT", "2525")
    monkeypatch.setenv("SMTP_USER", "cctv")
    monkeypatch.setenv("SMTP_PASSWORD", "x")
    monkeypatch.setenv("SENDER_EMAIL", "cctv@casino.local")
    monkeypatch.setattr(mailer.smtplib, "SMTP", FakeSMTP)
    mailer.send(["a@casino.local"], "Rapor", "Merhaba", [("rapor.pdf", b"%PDF-1", "application/pdf")])
    msg = sent["msg"]
    assert sent["server"] == ("mail.casino.local", 2525) and sent["tls"] and sent["login"] == "cctv"
    names = [p.get_filename() for p in msg.iter_attachments()]
    assert names == ["rapor.pdf"] and msg["To"] == "a@casino.local"
