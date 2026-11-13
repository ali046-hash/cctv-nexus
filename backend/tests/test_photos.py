"""Photo handling: streamed upload, file-signature check, originals kept byte for byte,
thumbnails and PDF copies, bounded memory."""
import asyncio
import hashlib
import io

from PIL import Image

import photos
import server


def run(factory):
    async def _go():
        return await factory()
    return asyncio.run(_go())


def _png(w, h, color=(200, 80, 40)):
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, "PNG")
    return buf.getvalue()


def _upload(client, hdr, name, data, ctype="image/png"):
    return client.post("/api/uploads", headers=hdr, files={"file": (name, data, ctype)})


def test_original_is_kept_byte_for_byte_and_thumbnail_is_small(client, admin):
    original = _png(2000, 1500)
    r = _upload(client, admin, "buyuk.png", original)
    assert r.status_code == 200, r.text
    fid = r.json()["id"]
    assert client.get(f"/api/uploads/{fid}", headers=admin).content == original
    thumb = client.get(f"/api/uploads/{fid}?size=thumb", headers=admin)
    assert thumb.status_code == 200 and thumb.headers["content-type"] == "image/jpeg"
    assert max(Image.open(io.BytesIO(thumb.content)).size) <= photos.THUMB_PX
    assert len(thumb.content) < len(original) / 10
    rec = run(lambda: server.db.files.find_one({"id": fid}, {"_id": 0}))
    assert rec["sha256"] == hashlib.sha256(original).hexdigest()
    assert rec["size"] == len(original)


def test_thumbnail_creation_never_changes_the_original(client, admin):
    original = _png(800, 600, (10, 120, 200))
    fid = _upload(client, admin, "ayna.png", original).json()["id"]
    client.get(f"/api/uploads/{fid}?size=thumb", headers=admin)
    # forget the stored preview and make it again from the original
    run(lambda: server.db.files.update_one({"id": fid}, {"$set": {"thumb_path": None}}))
    assert client.get(f"/api/uploads/{fid}?size=thumb", headers=admin).status_code == 200
    assert client.get(f"/api/uploads/{fid}", headers=admin).content == original


def test_missing_original_does_not_mark_the_photo_as_unpreviewable(client, admin):
    fid = _upload(client, admin, "kayip.png", _png(300, 200)).json()["id"]
    original = server._storage_file(run(lambda: server.db.files.find_one({"id": fid}))["storage_path"])
    stored_thumb = run(lambda: server.db.files.find_one({"id": fid}))["thumb_path"]
    run(lambda: server.db.files.update_one({"id": fid}, {"$set": {"thumb_path": None}}))
    original.rename(original.with_suffix(".moved"))
    try:
        assert client.get(f"/api/uploads/{fid}?size=thumb", headers=admin).status_code == 502
        assert run(lambda: server.db.files.find_one({"id": fid}))["thumb_path"] is None  # not recorded as ""
    finally:
        original.with_suffix(".moved").rename(original)
    assert client.get(f"/api/uploads/{fid}?size=thumb", headers=admin).status_code == 200
    assert stored_thumb is not None


def test_fake_image_is_refused_even_with_an_image_extension(client, admin):
    r = _upload(client, admin, "sahte.png", b"bu bir metin dosyasi, resim degil")
    assert r.status_code == 400


def test_oversize_upload_is_refused(client, admin):
    big = b"\x89PNG\r\n\x1a\n" + b"\0" * (server.MAX_UPLOAD_BYTES + 10)
    r = _upload(client, admin, "dev.png", big)
    assert r.status_code == 413


def test_heic_is_stored_and_served_without_a_thumbnail(client, admin):
    heic = b"\x00\x00\x00\x18ftypheic" + b"\x00" * 64
    r = _upload(client, admin, "telefon.heic", heic, "image/heic")
    assert r.status_code == 200, r.text
    fid = r.json()["id"]
    assert client.get(f"/api/uploads/{fid}", headers=admin).content == heic
    # no decoder for this format: the preview request returns the original bytes
    assert client.get(f"/api/uploads/{fid}?size=thumb", headers=admin).content == heic
    assert run(lambda: server.db.files.find_one({"id": fid}))["thumb_path"] == ""


def test_pdf_copy_is_small_and_undecodable_input_passes_through():
    original = _png(3000, 2000)
    small = photos.pdf_jpeg(original)
    im = Image.open(io.BytesIO(small))
    assert im.format == "JPEG" and max(im.size) <= photos.PDF_PX and len(small) < len(original)
    assert photos.pdf_jpeg(b"bozuk veri") == b"bozuk veri"


def test_byte_cache_stays_within_its_budget():
    cache = photos.ByteCache(10)
    cache.put("a", ("n", b"12345", "x"))
    cache.put("b", ("n", b"12345", "x"))
    assert cache.used == 10
    cache.put("c", ("n", b"123", "x"))
    assert cache.used <= 10 and cache.get("a") is None and cache.get("c") is not None
    cache.put("huge", ("n", b"x" * 11, "x"))
    assert cache.get("huge") is None


def test_pdf_builds_are_limited_to_two_at_a_time():
    assert server.PDF_SLOTS._value == 2


def test_incident_pdf_with_a_photo_still_builds(client, admin):
    fid = _upload(client, admin, "pdf.png", _png(1800, 1200)).json()["id"]
    inc = client.post("/api/incidents", headers=admin,
                      json={"date": "2026-10-25", "subject": "PDF testi", "images": [fid]}).json()
    r = client.get(f"/api/incidents/{inc['id']}/excel", headers=admin)
    assert r.status_code == 200 and r.content[:4] == b"%PDF"
