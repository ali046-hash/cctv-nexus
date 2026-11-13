"""Fictional names for the people in the lists.

The default lists used to hold real people's names. They were replaced with fictional names.
A backup made before that change still holds the real names, so a restore maps them again.

The public table (name_pseudonyms.json) keeps only keyed hashes: HMAC-SHA256 of the normalized
real value with NAME_PSEUDONYM_KEY (kept in the server's .env, never in the code). Without the
key nothing can be mapped, and the restore report says so.

Only list values are mapped: custom lookup lists, the team members list and the manager roster
names of the Manager Takip module. Operational records (incidents, shifts, cash counts, ...) are
not changed by a restore.
"""
import hashlib
import hmac
import json
import logging
import os
import re
import unicodedata
from pathlib import Path

logger = logging.getLogger(__name__)

TABLE_PATH = Path(os.environ.get("NAME_TABLE_PATH") or Path(__file__).resolve().parent / "name_pseudonyms.json")
_TABLE = None


def norm(value: str) -> str:
    s = unicodedata.normalize("NFC", value or "").replace("İ", "i").replace("I", "ı")
    return re.sub(r"\s+", " ", s.casefold()).strip()


def _table() -> dict:
    global _TABLE
    if _TABLE is None:
        try:
            _TABLE = json.loads(TABLE_PATH.read_text(encoding="utf-8")).get("table", {})
        except (OSError, ValueError):
            _TABLE = {}
    return _TABLE


def _key() -> bytes:
    return (os.environ.get("NAME_PSEUDONYM_KEY") or "").encode()


def enabled() -> bool:
    return bool(_key()) and bool(_table())


def _tr_upper(s: str) -> str:
    return s.replace("i", "İ").replace("ı", "I").upper()


def _tr_lower(s: str) -> str:
    return s.replace("I", "ı").replace("İ", "i").lower()


def fictional_for(value: str):
    """Fictional name for a real list value, keeping the source's letter case; None if unknown."""
    if not isinstance(value, str) or not value.strip() or not enabled():
        return None
    digest = hmac.new(_key(), norm(value).encode(), hashlib.sha256).hexdigest()
    fict = _table().get(digest)
    if not fict:
        return None
    if value.isupper():
        return _tr_upper(fict)
    if value.islower():
        return _tr_lower(fict)
    return fict


def map_value(value):
    mapped = fictional_for(value)
    return mapped if mapped is not None else value


def sanitize_dump(dump: dict):
    """Maps real names in the list collections of a backup dump. Returns (dump, report)."""
    report = {"enabled": enabled(), "changed": 0, "by_collection": {}}
    if not report["enabled"]:
        logger.warning("Name policy disabled: NAME_PSEUDONYM_KEY or the name table is missing; lists are restored as stored")
        return dump, report

    def count(collection, n):
        if n:
            report["by_collection"][collection] = report["by_collection"].get(collection, 0) + n
            report["changed"] += n

    for doc in dump.get("custom_lookups") or []:
        items = doc.get("items") or []
        new = [map_value(x) for x in items]
        count("custom_lookups", sum(1 for a, b in zip(items, new) if a != b))
        doc["items"] = new

    for row in dump.get("team_members") or []:
        if isinstance(row, dict) and isinstance(row.get("name"), str):
            new = map_value(row["name"])
            count("team_members", int(new != row["name"]))
            row["name"] = new

    for doc in dump.get("manager_shifts") or []:
        for m in doc.get("managers") or []:
            if isinstance(m, dict) and isinstance(m.get("name"), str):
                new = map_value(m["name"])
                count("manager_shifts.managers", int(new != m["name"]))
                m["name"] = new  # the roster name only; ids and entries are kept as they are
    return dump, report
