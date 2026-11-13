"""Name policy: restore maps real names in the lists to fictional names. Uses a synthetic test value
and a test key, never real data."""
import hashlib
import hmac
import json

import pytest

import name_policy

KEY = "unit-test-key-not-real"
REAL = "Örnek Gerçek Kişi"           # synthetic test value
REAL_UPPER = "ÖRNEK GERÇEK KİŞİ"     # Turkish upper case (dotted İ), as stored in the lists
FAKE = "Kurgu Ad Soyad"


@pytest.fixture()
def table(tmp_path, monkeypatch):
    digest = hmac.new(KEY.encode(), name_policy.norm(REAL).encode(), hashlib.sha256).hexdigest()
    path = tmp_path / "name_pseudonyms.json"
    path.write_text(json.dumps({"version": 1, "table": {digest: FAKE}}), encoding="utf-8")
    monkeypatch.setattr(name_policy, "TABLE_PATH", path)
    monkeypatch.setattr(name_policy, "_TABLE", None)
    monkeypatch.setenv("NAME_PSEUDONYM_KEY", KEY)
    yield path
    monkeypatch.setattr(name_policy, "_TABLE", None)


def test_mapping_keeps_the_letter_case_of_the_source(table):
    assert name_policy.map_value(REAL) == FAKE
    assert name_policy.map_value(REAL_UPPER) == "KURGU AD SOYAD"
    assert name_policy.map_value(name_policy.norm(REAL)) == "kurgu ad soyad"  # lower-case source
    assert name_policy.map_value("Başka Biri") == "Başka Biri"  # unknown values are left alone


def test_restore_maps_lists_only(table):
    dump = {
        "custom_lookups": [{"name": "managers", "items": [REAL_UPPER, "Kamera 4"]}],
        "team_members": [{"name": REAL}],
        "manager_shifts": [{"month": "2026-11", "managers": [{"id": "m1", "name": REAL_UPPER}],
                            "entries": {"m1": {"01": {"in": "20:00", "out": "04:00"}}}}],
        "incidents": [{"id": "i1", "subject": "Olay", "guest": REAL}],  # records are not changed
    }
    out, report = name_policy.sanitize_dump(dump)
    assert out["custom_lookups"][0]["items"] == ["KURGU AD SOYAD", "Kamera 4"]
    assert out["team_members"][0]["name"] == FAKE
    assert out["manager_shifts"][0]["managers"][0]["name"] == "KURGU AD SOYAD"
    assert out["manager_shifts"][0]["entries"] == {"m1": {"01": {"in": "20:00", "out": "04:00"}}}
    assert out["incidents"][0]["guest"] == REAL
    assert report["enabled"] is True and report["changed"] == 3


def test_without_key_nothing_is_mapped_and_the_report_says_so(table, monkeypatch):
    monkeypatch.setenv("NAME_PSEUDONYM_KEY", "")
    dump = {"team_members": [{"name": REAL}]}
    out, report = name_policy.sanitize_dump(dump)
    assert out["team_members"][0]["name"] == REAL
    assert report["enabled"] is False and report["changed"] == 0
