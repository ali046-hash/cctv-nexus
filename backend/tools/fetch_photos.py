"""Copies uploaded photos from a running CCTV Nexus server into the local storage folder.

Used when moving to a new server: restore the database from a backup file first,
then run this to bring the photo files over. The old server is only read from.

    python tools/fetch_photos.py --server https://old-host --backup yedek.json.gz --user admin

Already present files are skipped, so the script can be re-run safely.
"""
import argparse
import getpass
import gzip
import os
import sys
from pathlib import Path

import requests
from bson import json_util
from dotenv import load_dotenv

BACKEND = Path(__file__).resolve().parents[1]
load_dotenv(BACKEND / ".env")
STORAGE_DIR = Path(os.environ.get("STORAGE_DIR") or (BACKEND / "storage")).resolve()


def target_for(storage_path: str) -> Path:
    target = (STORAGE_DIR / storage_path).resolve()
    if STORAGE_DIR not in target.parents:
        raise ValueError(f"unsafe storage path: {storage_path}")
    return target


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--server", required=True, help="old server address, e.g. https://example.com")
    ap.add_argument("--backup", required=True, help="backup file (.json.gz) downloaded from that server")
    ap.add_argument("--user", default="admin")
    ap.add_argument("--dry-run", action="store_true", help="only list what would be downloaded")
    args = ap.parse_args()

    dump = json_util.loads(gzip.decompress(Path(args.backup).read_bytes()).decode())
    files = [f for f in dump.get("files", [])
             if f.get("id") and f.get("storage_path") and not f.get("is_deleted")]
    todo = [f for f in files if not target_for(f["storage_path"]).is_file()]
    print(f"{len(files)} photo records in backup, {len(files) - len(todo)} already present, {len(todo)} to fetch")
    print(f"Storage folder: {STORAGE_DIR}")
    if args.dry_run or not todo:
        return 0

    base = args.server.rstrip("/") + "/api"
    password = getpass.getpass(f"Password for {args.user} on {args.server}: ")
    r = requests.post(f"{base}/auth/login", json={"username": args.user, "password": password}, timeout=30)
    if r.status_code != 200:
        print(f"Login failed ({r.status_code}): {r.text[:200]}")
        return 1
    token = r.json()["token"]

    ok = failed = 0
    with requests.Session() as s:
        s.headers["Authorization"] = f"Bearer {token}"
        for i, f in enumerate(todo, 1):
            try:
                resp = s.get(f"{base}/uploads/{f['id']}", timeout=120)  # token only in the Authorization header
                if resp.status_code != 200 or not resp.content:
                    raise RuntimeError(f"HTTP {resp.status_code}")
                target = target_for(f["storage_path"])
                target.parent.mkdir(parents=True, exist_ok=True)
                tmp = target.with_suffix(target.suffix + ".part")
                tmp.write_bytes(resp.content)
                os.replace(tmp, target)
                ok += 1
            except Exception as e:  # keep going, report at the end
                failed += 1
                print(f"  ! {f['id']} ({f.get('original_filename', '')}): {e}")
            if i % 25 == 0:
                print(f"  {i}/{len(todo)}")
    print(f"Done: {ok} downloaded, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
