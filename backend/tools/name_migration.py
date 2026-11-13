"""Applies the fictional-name policy to the LISTS of a database (lookup lists, team members,
manager roster names). Operational records (incidents, shifts, cash counts, ...) are not touched.

    python tools/name_migration.py                       # dry run: counts only, writes nothing
    python tools/name_migration.py --apply --snapshot-dir <empty folder>

--apply first saves a consistent snapshot of the whole instance (mongodump --oplog) into the
given empty folder and refuses to run without it. Running it twice changes nothing the second time.
"""
import argparse
import asyncio
import copy
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

import name_policy  # noqa: E402
import server  # noqa: E402  (the same database connection the application uses)


def _default_tools() -> Path:
    return Path(os.environ.get("MONGO_TOOLS_DIR") or ROOT.parent / ".local" / "mongodb-tools" / "bin")


def take_snapshot(uri: str, out: Path, tools: Path) -> None:
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"snapshot folder is not empty: {out}")
    out.mkdir(parents=True, exist_ok=True)
    exe = tools / ("mongodump.exe" if os.name == "nt" else "mongodump")
    subprocess.run([str(exe), "--uri", uri, "--oplog", "--gzip", "--out", str(out), "--quiet"], check=True)


async def plan(db):
    """Returns (changes, report). changes: list of (collection, key, update-dict)."""
    docs = {
        "custom_lookups": await db.custom_lookups.find({}, {"_id": 0}).to_list(None),
        "team_members": await db.team_members.find({}, {"_id": 0}).to_list(None),
        "manager_shifts": await db.manager_shifts.find({}, {"_id": 0}).to_list(None),
    }
    before = copy.deepcopy(docs)
    after, report = name_policy.sanitize_dump(copy.deepcopy(docs))
    changes = []
    for lk_old, lk_new in zip(before["custom_lookups"], after["custom_lookups"]):
        if lk_old["items"] != lk_new["items"]:
            changes.append(("custom_lookups", {"name": lk_old["name"]}, {"items": lk_new["items"]}))
    for tm_old, tm_new in zip(before["team_members"], after["team_members"]):
        if tm_old["name"] != tm_new["name"]:
            changes.append(("team_members", {"name": tm_old["name"]}, {"name": tm_new["name"]}))
    for ms_old, ms_new in zip(before["manager_shifts"], after["manager_shifts"]):
        if ms_old["managers"] != ms_new["managers"]:
            changes.append(("manager_shifts", {"month": ms_old["month"]}, {"managers": ms_new["managers"]}))
    summary = {
        "policy_enabled": report["enabled"],
        "documents": {k: len(v) for k, v in docs.items()},
        "documents_to_change": len(changes),
        "values_to_change": report["changed"],
        "by_collection": report["by_collection"],
    }
    return changes, summary


async def apply(db, changes):
    for collection, key, update in changes:
        await db[collection].update_one(key, {"$set": update})


async def main_async(args):
    db = server.db
    changes, summary = await plan(db)
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    if not args.apply:
        print("dry run: nothing written")
        return 0
    if not summary["policy_enabled"]:
        raise SystemExit("name policy is disabled (NAME_PSEUDONYM_KEY or the table is missing)")
    if not changes:
        print("nothing to change")
        return 0
    take_snapshot(os.environ["MONGO_URL"], Path(args.snapshot_dir), Path(args.tools_dir))
    await apply(db, changes)
    await server.audit("namepolicy", "lists", "apply", {"username": "name-migration"},
                       f"{summary['values_to_change']} liste değeri · {summary['documents_to_change']} belge")
    _, after_summary = await plan(db)
    print("after apply:", json.dumps({"documents_to_change": after_summary["documents_to_change"],
                                      "values_to_change": after_summary["values_to_change"]}))
    return 0 if after_summary["values_to_change"] == 0 else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="write the changes (after a snapshot)")
    ap.add_argument("--snapshot-dir", help="empty folder for the snapshot (required with --apply)")
    ap.add_argument("--tools-dir", default=str(_default_tools()), help="folder with mongodump")
    args = ap.parse_args()
    if args.apply and not args.snapshot_dir:
        raise SystemExit("--apply needs --snapshot-dir")
    sys.exit(asyncio.run(main_async(args)))


if __name__ == "__main__":
    main()
