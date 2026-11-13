"""Paging of the long lists: page size, total count header, no overlap between pages, search fields."""


def _logs(client, hdr, n, category="hotel"):
    ids = []
    for i in range(n):
        r = client.post("/api/logs", headers=hdr, json={"date": "2026-10-0%d" % (i + 1), "message": f"Kayıt {i}", "category": category})
        assert r.status_code == 200, r.text
        ids.append(r.json()["id"])
    return ids


def test_logs_are_paged_with_total_count(client, admin):
    ids = _logs(client, admin, 5, category="sayfa-testi")
    first = client.get("/api/logs?category=sayfa-testi&limit=2", headers=admin)
    second = client.get("/api/logs?category=sayfa-testi&limit=2&skip=2", headers=admin)
    third = client.get("/api/logs?category=sayfa-testi&limit=2&skip=4", headers=admin)
    assert first.headers["x-total-count"] == "5"
    got = [r["id"] for r in first.json() + second.json() + third.json()]
    assert len(first.json()) == 2 and len(second.json()) == 2 and len(third.json()) == 1
    assert sorted(got) == sorted(ids) and len(set(got)) == 5  # every record once, no overlap


def test_log_search_matches_author_and_date_too(client, admin, make_user):
    hdr, _ = make_user("vardiya_amiri")
    client.post("/api/logs", headers=hdr, json={"date": "2026-09-14", "message": "Sıradan not", "category": "arama-testi"})
    by_author = client.get("/api/logs?category=arama-testi&q=vardiya_amiri", headers=admin).json()
    by_date = client.get("/api/logs?category=arama-testi&q=2026-09-14", headers=admin).json()
    by_text = client.get("/api/logs?category=arama-testi&q=sıradan", headers=admin).json()
    assert len(by_author) == 1 and len(by_date) == 1 and len(by_text) == 1


def test_page_size_is_capped(client, admin):
    assert client.get("/api/logs?limit=5000", headers=admin).status_code == 422
    assert client.get("/api/logs?skip=-1", headers=admin).status_code == 422


def test_blacklist_is_paged(client, admin):
    for i in range(3):
        assert client.post("/api/blacklist", headers=admin, json={"date": "2026-08-0%d" % (i + 1), "subject": f"Sayfa {i}"}).status_code == 200
    r = client.get("/api/blacklist?limit=2", headers=admin)
    assert len(r.json()) == 2 and int(r.headers["x-total-count"]) >= 3


def test_audit_list_is_paged_for_admin_only(client, admin, make_user):
    hdr, _ = make_user("sayfa_denetim")
    client.post("/api/incidents", headers=admin, json={"date": "2026-08-10", "subject": "Denetim sayfası"})
    r = client.get("/api/audit-logs?limit=3", headers=admin)
    assert r.status_code == 200 and len(r.json()) <= 3 and int(r.headers["x-total-count"]) >= len(r.json())
    assert client.get("/api/audit-logs?limit=3", headers=hdr).status_code == 403
