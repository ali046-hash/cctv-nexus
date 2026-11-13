"""The audit trail's hash chain, shared by the web server and the command-line tools.

Every chained entry stores its sequence number (seq), the hash of the entry before it (prev)
and its own hash. Changing, removing or inserting an entry breaks the chain. Entries written
before the chain existed have no seq and are counted as "legacy".
"""
import hashlib
import json
import uuid
from datetime import datetime, timezone

GENESIS = "0" * 64


def entry_hash(prev: str, entry: dict) -> str:
    body = {k: v for k, v in entry.items() if k != "hash"}
    return hashlib.sha256((prev + json.dumps(body, ensure_ascii=False, sort_keys=True, default=str)).encode()).hexdigest()


def new_entry(entity: str, entity_id: str, action: str, username: str, label: str = "", changes=None) -> dict:
    """An entry with the same fields the web server writes; seq, prev and hash are added by chain()."""
    return {
        "id": str(uuid.uuid4()),
        "entity": entity,
        "entity_id": entity_id,
        "label": label,
        "action": action,
        "username": username,
        "at": datetime.now(timezone.utc).isoformat(),
        "changes": changes or [],
    }


def chain(entry: dict, last: dict | None) -> dict:
    """Links an entry to the last chained entry ({seq, hash} or None)."""
    entry["seq"] = (last["seq"] + 1) if last else 1
    entry["prev"] = last["hash"] if last else GENESIS
    entry["hash"] = entry_hash(entry["prev"], entry)
    return entry


def append_sync(collection, entry: dict, attempts: int = 5) -> dict:
    """Adds an entry to the chain from a command-line tool (pymongo), also while the web server
    writes entries: the unique index on seq rejects a sequence number taken in between, and the
    entry is linked again to the new last one."""
    from pymongo.errors import DuplicateKeyError
    for attempt in range(attempts):
        last = collection.find_one({"seq": {"$exists": True}}, {"_id": 0, "seq": 1, "hash": 1}, sort=[("seq", -1)])
        for k in ("seq", "prev", "hash"):
            entry.pop(k, None)
        chain(entry, last)
        try:
            collection.insert_one(dict(entry))
            return entry
        except DuplicateKeyError:
            if attempt == attempts - 1:
                raise
    return entry


def verify_rows(rows, legacy: int = 0) -> dict:
    """rows: the chained entries sorted by seq."""
    expected_seq, prev, checked = 1, GENESIS, 0
    for row in rows:
        if row.get("seq") != expected_seq:
            return {"ok": False, "problem": "sequence", "at_seq": row.get("seq"), "expected_seq": expected_seq, "checked": checked, "legacy": legacy}
        if row.get("prev") != prev:
            return {"ok": False, "problem": "link", "at_seq": row.get("seq"), "checked": checked, "legacy": legacy}
        if entry_hash(prev, row) != row.get("hash"):
            return {"ok": False, "problem": "content", "at_seq": row.get("seq"), "checked": checked, "legacy": legacy}
        prev, expected_seq, checked = row["hash"], expected_seq + 1, checked + 1
    return {"ok": True, "checked": checked, "legacy": legacy, "last_seq": checked}
