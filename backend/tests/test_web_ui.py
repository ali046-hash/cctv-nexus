"""The API process also serves the compiled web UI (single LAN address)."""


def test_root_and_client_routes_return_app_shell(client):
    for path in ("/", "/incidents", "/cash-count/abc", "/manager-takip"):
        r = client.get(path)
        assert r.status_code == 200, path
        assert r.text.startswith("<!doctype html>")
        assert r.headers["cache-control"] == "no-cache"


def test_static_assets_are_cached_long(client):
    r = client.get("/static/js/main.abc123.js")
    assert r.status_code == 200 and r.text == "console.log(1)"
    assert "immutable" in r.headers["cache-control"]
    img = client.get("/banners/cctv.jpg")
    assert img.status_code == 200 and img.content == b"\xff\xd8\xff"


def test_missing_files_are_404_and_head_works(client):
    assert client.get("/favicon.ico").status_code == 404
    assert client.get("/static/js/old.deadbeef.js").status_code == 404
    assert client.head("/").status_code == 200


def test_api_paths_are_never_shadowed(client):
    assert client.get("/api/").json()["status"] == "ok"
    r = client.get("/api/does-not-exist")
    assert r.status_code == 404 and r.headers["content-type"].startswith("application/json")
    assert client.get("/api/incidents").status_code == 401  # still protected


def test_files_outside_the_ui_folder_are_not_served(client):
    for path in ("/..%2F..%2Fbackend%2F.env", "/%2e%2e/%2e%2e/server.py", "/../server.py"):
        r = client.get(path)
        assert "JWT_SECRET" not in r.text and "import" not in r.text
