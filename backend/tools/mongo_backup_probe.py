"""Verifies, with real MongoDB commands, the behaviour the backup design relies on.

Starts its own throw-away mongod instances in a scratch folder (ports 27117-27122),
never connects to the live or test databases, and prints a PASS/FAIL report.

    python tools/mongo_backup_probe.py --mongod <path/to/mongod> --tools <dir with mongodump>

Checks
  P1  mongodump --oplog is refused together with --db (whole-instance dumps only)
  P2  control: a dump WITHOUT --oplog taken during writes can be internally inconsistent
  P3  a dump WITH --oplog taken during writes restores to one consistent point in time
  P4  incremental oplog files (mongodump of local.oplog.rs with a ts range) replayed on
      top of the full dump reproduce the source exactly; overlapping ranges are harmless
  P5  --oplogLimit stops replay at a timestamp (inclusive or exclusive is measured)
  P6  restoring only the main database: mongorestore refuses --oplogReplay together with
      --nsInclude/--nsExclude (a-c, observed); the staging-instance method works (d)
  P7  oplog truncation: without retention old entries are dropped (gap detectable);
      with oplogMinRetentionHours they are kept even when the size limit is exceeded
  P8  restart: oplog survives a shutdown untouched and the chain continues without gap
  P9  oplog growth for a simulated CCTV Nexus day -> days of history per 5 GiB
"""
import argparse
import gzip
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import bson
from bson import json_util
from bson.timestamp import Timestamp
from pymongo import MongoClient
from pymongo.errors import AutoReconnect, ConnectionFailure, OperationFailure

MAIN = "cctv_nexus"
AUDIT = "cctv_nexus_audit"
OPS_PER_ITER = 6
RESULTS = []


def log(msg):
    print(msg, flush=True)


def record(code, ok, detail):
    RESULTS.append({"check": code, "result": "PASS" if ok else "FAIL", "detail": detail})
    log(f"[{'PASS' if ok else 'FAIL'}] {code}: {detail}")


# ---------------- instances ----------------

class Mongod:
    def __init__(self, exe, root, port, name, oplog_mb=5120, retention_h=168):
        self.exe, self.port, self.name = exe, port, name
        self.dir = root / f"db{port}"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.args = [exe, "--dbpath", str(self.dir), "--port", str(port), "--bind_ip", "127.0.0.1",
                     "--replSet", name, "--oplogSize", str(oplog_mb),
                     "--oplogMinRetentionHours", str(retention_h)]
        self.proc = None
        self.logfile = root / f"mongod{port}.log"

    @property
    def uri(self):
        return f"mongodb://127.0.0.1:{self.port}/?directConnection=true"

    def client(self):
        return MongoClient(self.uri, serverSelectionTimeoutMS=20000)

    def start(self, initiate=True):
        self.proc = subprocess.Popen(self.args, stdout=open(self.logfile, "ab"), stderr=subprocess.STDOUT)
        c = self.client()
        deadline = time.time() + 60
        while True:
            try:
                c.admin.command("ping")
                break
            except ConnectionFailure:
                if time.time() > deadline:
                    raise
                time.sleep(0.5)
        if initiate:
            try:
                c.admin.command("replSetInitiate", {"_id": self.name, "members": [{"_id": 0, "host": f"127.0.0.1:{self.port}"}]})
            except OperationFailure as e:
                if e.code != 23:  # AlreadyInitialized
                    raise
        while not c.admin.command("hello").get("isWritablePrimary"):
            time.sleep(0.3)
        return self

    def stop(self):
        try:
            self.client().admin.command("shutdown")
        except (AutoReconnect, ConnectionFailure, OperationFailure):
            pass
        if self.proc:
            self.proc.wait(timeout=60)
            self.proc = None


# ---------------- helpers ----------------

class ToolDir:
    """tools / "mongodump" -> full path, with .exe on Windows."""

    def __init__(self, path):
        self.path = Path(path)

    def __truediv__(self, name):
        return str(self.path / (name + (".exe" if os.name == "nt" else "")))


def latest_ts(c) -> Timestamp:
    return c.local["oplog.rs"].find().sort("$natural", -1).limit(1).next()["ts"]


def oldest_ts(c) -> Timestamp:
    return c.local["oplog.rs"].find().sort("$natural", 1).limit(1).next()["ts"]


def run(cmd, expect_ok=True):
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    out = (p.stdout or "") + (p.stderr or "")
    if expect_ok and p.returncode != 0:
        raise RuntimeError(f"command failed ({p.returncode}): {' '.join(map(str, cmd))}\n{out[-2000:]}")
    return p.returncode, out


def read_bson_file(path: Path):
    """Reads a dump file. Note: with --gzip, mongodump writes oplog.bson gzip-compressed
    while keeping the .bson name, so the content is sniffed rather than the extension."""
    if not path.exists():
        path = path.with_name(path.name + ".gz")
        if not path.exists():
            return []
    data = path.read_bytes()
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    return bson.decode_all(data)


def db_digest(c, dbname):
    out = {}
    db = c[dbname]
    for name in sorted(db.list_collection_names()):
        if name.startswith("system."):
            continue
        h = hashlib.sha256()
        n = 0
        for d in db[name].find().sort("_id", 1):
            h.update(json_util.dumps(d, sort_keys=True).encode())
            n += 1
        out[name] = (n, h.hexdigest())
    return out


# ---------------- deterministic workload ----------------
# One iteration n = 6 operations, always in this order:
#   1 insert pair_a{_id:n}  2 insert pair_b{_id:n}  3 set state.n=n
#   4 insert churn{_id:n}   5 delete churn{_id:n-10} 6 insert audit entry (other database)
# Any point-in-time snapshot of the main database therefore equals the state after
# some prefix k of this sequence; a torn (inconsistent) snapshot matches no k.

def expected_state(k):
    m, r = divmod(k, OPS_PER_ITER)
    a = m + (r >= 1)
    b = m + (r >= 2)
    s = m + (r >= 3)
    churn = set(range(max(1, m - 9), m + 1))
    if r >= 4:
        churn.add(m + 1)
    if r >= 5:
        churn.discard(m + 1 - 10)
    return a, b, s, churn


def observed_state(c):
    db = c[MAIN]
    a_ids = sorted(d["_id"] for d in db.pair_a.find({"_id": {"$gt": 0}}, {"_id": 1}))
    b_ids = sorted(d["_id"] for d in db.pair_b.find({"_id": {"$gt": 0}}, {"_id": 1}))
    st = db.state.find_one({"_id": "s"}) or {"n": 0}
    churn = {d["_id"] for d in db.churn.find({}, {"_id": 1})}
    a_ok = a_ids == list(range(1, len(a_ids) + 1))
    b_ok = b_ids == list(range(1, len(b_ids) + 1))
    return len(a_ids), len(b_ids), st["n"], churn, a_ok and b_ok


def consistent_prefix(c):
    """Returns k if the main database equals the state after k operations, else None."""
    a, b, s, churn, contiguous = observed_state(c)
    if not contiguous:
        return None
    for k in range(max(0, (a - 1) * OPS_PER_ITER), (a + 1) * OPS_PER_ITER + 1):
        if expected_state(k) == (a, b, s, churn):
            return k
    return None


class Writer(threading.Thread):
    def __init__(self, uri, start_n=1, delay=0.0):
        super().__init__(daemon=True)
        self.c = MongoClient(uri)
        self.n = start_n
        self.delay = delay
        self.stop_ev = threading.Event()

    def run(self):
        db, adb = self.c[MAIN], self.c[AUDIT]
        while not self.stop_ev.is_set():
            n = self.n
            db.pair_a.insert_one({"_id": n, "v": "a" * 50})
            db.pair_b.insert_one({"_id": n, "v": "b" * 50})
            db.state.update_one({"_id": "s"}, {"$set": {"n": n}}, upsert=True)
            db.churn.insert_one({"_id": n})
            db.churn.delete_one({"_id": n - 10})
            adb.entries.insert_one({"seq": n, "msg": "audit"})
            self.n += 1
            if self.delay:
                time.sleep(self.delay)

    def stop(self):
        self.stop_ev.set()
        self.join()


def seed_padding(c, docs=150_000):
    """Large collections so a dump takes long enough for writes to land in between."""
    pad = "p" * 450
    for coll in ("pair_a", "pair_b"):
        batch = [{"_id": -i, "pad": pad} for i in range(1, docs + 1)]
        for i in range(0, len(batch), 10_000):
            c[MAIN][coll].insert_many(batch[i:i + 10_000], ordered=False)


# ---------------- checks ----------------

def p1(tools, src, work):
    rc, out = run([tools / "mongodump", "--uri", src.uri, "--db", MAIN, "--oplog", "--out", str(work / "p1")], expect_ok=False)
    refused = rc != 0 and "oplog" in out.lower()
    record("P1", refused, f"mongodump --db {MAIN} --oplog exit={rc}: {out.strip().splitlines()[-1][:160] if out.strip() else ''}")


def p2(tools, src, work):
    w = Writer(src.uri)
    w.start()
    time.sleep(1)
    run([tools / "mongodump", "--uri", src.uri, "--db", MAIN, "--numParallelCollections", "1", "--out", str(work / "p2"), "--quiet"])
    w.stop()
    a = [d for d in read_bson_file(work / "p2" / MAIN / "pair_a.bson") if d["_id"] > 0]
    b = [d for d in read_bson_file(work / "p2" / MAIN / "pair_b.bson") if d["_id"] > 0]
    skew = abs(len(a) - len(b))
    # Informational: shows why --oplog is needed. A skew > 1 is impossible at one point in time.
    record("P2", True, f"without --oplog: pair_a={len(a)} pair_b={len(b)} -> skew {skew} "
                       f"({'inconsistent snapshot observed' if skew > 1 else 'no skew this run'})")
    return w.n


def p3(tools, src, dst, work, start_n):
    c = src.client()
    w = Writer(src.uri, start_n=start_n)
    w.start()
    time.sleep(1)
    t_before = latest_ts(c)
    run([tools / "mongodump", "--uri", src.uri, "--oplog", "--gzip", "--out", str(work / "full"), "--quiet"])
    t_after_dump = latest_ts(c)
    oplog_entries = read_bson_file(work / "full" / "oplog.bson")
    t_full = oplog_entries[-1]["ts"] if oplog_entries else t_before
    run([tools / "mongorestore", "--uri", dst.uri, "--gzip", "--oplogReplay", "--drop", "--dir", str(work / "full"), "--quiet"])
    k = consistent_prefix(dst.client())
    ops_during = c.local["oplog.rs"].count_documents({"ts": {"$gt": t_before, "$lte": t_after_dump}, "ns": {"$regex": f"^{MAIN}\\."}})
    record("P3", k is not None,
           f"full dump with --oplog during writes: restored state = exact prefix k={k} of the operation sequence; "
           f"{len(oplog_entries)} oplog entries captured in dump, {ops_during} main-db writes happened while dumping")
    return w, t_full


def dump_incremental(tools, src, work, name, t_from, t_to):
    q = {"ts": {"$gt": t_from, "$lte": t_to}, "ns": {"$regex": f"^{MAIN}\\."}}
    out = work / name
    run([tools / "mongodump", "--uri", src.uri, "--db", "local", "--collection", "oplog.rs",
         "--query", json_util.dumps(q), "--out", str(out), "--quiet"])
    return out / "local" / "oplog.rs.bson"


def replay(tools, dst, oplog_file, work, limit=None):
    empty = work / "empty"
    empty.mkdir(exist_ok=True)
    cmd = [tools / "mongorestore", "--uri", dst.uri, "--oplogReplay", "--oplogFile", str(oplog_file), "--dir", str(empty)]
    if limit is not None:
        cmd += ["--oplogLimit", f"{limit.time}:{limit.inc}"]
    return run(cmd, expect_ok=False)


def p4_p5(tools, src, dst, work, writer, t_full):
    c = src.client()
    time.sleep(2)
    t1 = latest_ts(c)
    incr1 = dump_incremental(tools, src, work, "incr1", t_full, t1)
    time.sleep(2)
    writer.stop()
    t2 = latest_ts(c)
    incr2 = dump_incremental(tools, src, work, "incr2", t1, t2)
    n1, n2 = len(read_bson_file(incr1)), len(read_bson_file(incr2))
    audit_in_files = sum(1 for e in read_bson_file(incr1) + read_bson_file(incr2) if e["ns"].startswith(AUDIT))

    # P5 first (on a copy of the full restore): stop exactly at an insert into pair_a
    entries2 = read_bson_file(incr2)
    target = next(e for e in entries2[len(entries2) // 2:] if e["op"] == "i" and e["ns"] == f"{MAIN}.pair_a")
    q = target["o"]["_id"]
    rc1, out1 = replay(tools, dst, incr1, work)
    rc2, out2 = replay(tools, dst, incr2, work, limit=target["ts"])
    a_max = observed_state(dst.client())[0]
    k = consistent_prefix(dst.client())
    if a_max == q - 1:
        mode = "EXCLUSIVE (the entry at the limit is NOT applied)"
    elif a_max == q:
        mode = "INCLUSIVE (the entry at the limit IS applied)"
    else:
        mode = f"unexpected: pair_a max {a_max}, limit entry inserts {q}"
    record("P5", rc1 == 0 and rc2 == 0 and k is not None and a_max in (q - 1, q),
           f"--oplogLimit at insert pair_a#{q}: restored pair_a max={a_max} -> {mode}; consistent prefix k={k}")

    # P4: replay the rest of incr2 (overlapping with what is already applied) and compare
    rc3, out3 = replay(tools, dst, incr2, work)
    same = db_digest(c, MAIN) == db_digest(dst.client(), MAIN)
    record("P4", rc1 == 0 and rc3 == 0 and same and audit_in_files == 0,
           f"full + incr1 ({n1} entries) + incr2 ({n2} entries, partly re-applied = overlap) -> "
           f"target identical to source: {same}; audit entries in incrementals: {audit_in_files}; "
           f"replay exit codes {rc1}/{rc2}/{rc3}")
    if not same or rc3:
        log(out3[-1500:])
    return t2


def _last_error(out):
    lines = [ln for ln in out.strip().splitlines() if ln.strip()]
    err = [ln for ln in lines if "Failed" in ln or "error" in ln.lower()]
    return (err or lines or [""])[-1][:220]


def p6(tools, src, work):
    """Restoring only the main database from a whole-instance --oplog dump."""
    root = work / "p6"
    inst = Mongod(src.exe, root, 27120, "probe-ns").start()
    try:
        c = inst.client()
        # a) as documented: --nsInclude together with --oplogReplay on the unmodified dump
        rc, out = run([tools / "mongorestore", "--uri", inst.uri, "--gzip", "--oplogReplay", "--nsInclude", f"{MAIN}.*",
                       "--dir", str(work / "full")], expect_ok=False)
        record("P6a", True, f"(observation) --nsInclude {MAIN}.* + --oplogReplay on the raw dump: exit={rc}"
                            + (f" -> {_last_error(out)}" if rc else ""))
        for name in c.list_database_names():
            if name.startswith(MAIN):
                c.drop_database(name)
        # b) workaround: keep only main-db entries in the dump's oplog, then restore with --nsInclude
        filtered = work / "full_filtered"
        shutil.copytree(work / "full", filtered)
        entries = [e for e in read_bson_file(filtered / "oplog.bson") if e.get("ns", "").startswith(MAIN + ".")]
        (filtered / "oplog.bson").write_bytes(gzip.compress(b"".join(bson.encode(e) for e in entries)))
        rc2, out2 = run([tools / "mongorestore", "--uri", inst.uri, "--gzip", "--oplogReplay", "--nsInclude", f"{MAIN}.*",
                         "--dir", str(filtered)], expect_ok=False)
        record("P6b", True, f"(observation) oplog pre-filtered to {MAIN}.* + --nsInclude: exit={rc2}"
                            + (f" -> {_last_error(out2)}" if rc2 else ""))
        rc3, out3 = run([tools / "mongorestore", "--uri", inst.uri, "--gzip", "--oplogReplay", "--drop",
                         "--nsExclude", f"{AUDIT}.*", "--nsExclude", "admin.*", "--nsExclude", "config.*",
                         "--dir", str(filtered)], expect_ok=False)
        record("P6c", True, f"(observation) pre-filtered oplog + --nsExclude audit/admin/config: exit={rc3}"
                            + (f" -> {_last_error(out3)}" if rc3 else ""))
    finally:
        inst.stop()

    # d) the method the restore will use: whole dump + oplog into a throw-away staging
    #    instance, then copy only the main database into the live one
    stage = Mongod(src.exe, root / "stage", 27121, "probe-stage").start()
    live = Mongod(src.exe, root / "live", 27122, "probe-live").start()
    try:
        run([tools / "mongorestore", "--uri", stage.uri, "--gzip", "--oplogReplay", "--dir", str(work / "full"), "--quiet"])
        lc = live.client()
        lc[AUDIT].entries.insert_one({"seq": -1, "msg": "live audit"})
        run([tools / "mongodump", "--uri", stage.uri, "--db", MAIN, "--gzip", "--out", str(root / "main_only"), "--quiet"])
        rc4, out4 = run([tools / "mongorestore", "--uri", live.uri, "--gzip", "--drop", "--nsInclude", f"{MAIN}.*",
                         "--dir", str(root / "main_only"), "--quiet"], expect_ok=False)
        k = consistent_prefix(lc)
        same = db_digest(stage.client(), MAIN) == db_digest(lc, MAIN)
        audit_ok = list(lc[AUDIT].entries.find({}, {"_id": 0})) == [{"seq": -1, "msg": "live audit"}]
        record("P6d", rc4 == 0 and k is not None and same and audit_ok,
               f"staging restore (full + oplog) then copy {MAIN} only: exit={rc4}; consistent prefix k={k}; "
               f"identical to staging: {same}; audit already in the target untouched: {audit_ok}")
    finally:
        stage.stop()
        live.stop()


def p8(tools, src, dst, work, t_chain):
    c = src.client()
    first, last = oldest_ts(c), latest_ts(c)
    src.stop()
    time.sleep(3)
    src.start(initiate=False)
    c = src.client()
    first2, last_after_restart = oldest_ts(c), latest_ts(c)
    # writes after the restart, then the next incremental continues from the chain point
    w = Writer(src.uri, start_n=observed_state(c)[0] + 1)
    w.start()
    time.sleep(1.5)
    w.stop()
    t3 = latest_ts(c)
    no_gap = oldest_ts(c) <= t_chain
    incr3 = dump_incremental(tools, src, work, "incr3", t_chain, t3)
    rc, _ = replay(tools, dst, incr3, work)
    same = db_digest(c, MAIN) == db_digest(dst.client(), MAIN)
    record("P8", first2 == first and no_gap and rc == 0 and same,
           f"after shutdown/restart oldest oplog entry unchanged: {first2 == first}; chain point still covered: {no_gap}; "
           f"incr3 after restart replayed, target identical: {same}")


def _overfill(c, wait_s):
    """Writes 1.3 GB into a 990 MB oplog, then keeps forcing checkpoints and trickling small
    writes (truncation runs in the background, after a checkpoint, when woken by writes).
    Returns (seconds until the mark was truncated or None, oplog size in MB)."""
    c.junk.marker.insert_one({"m": time.time()})
    mark = latest_ts(c)
    blob = b"\0" * (1024 * 1024)
    for i in range(1300):
        c.junk.data.insert_one({"i": i, "b": blob})
    t0 = time.time()
    while time.time() - t0 < wait_s:
        c.admin.command("fsync")
        c.junk.trickle.insert_one({"t": time.time()})
        if oldest_ts(c) > mark:
            return time.time() - t0, c.local.command("collStats", "oplog.rs")["size"] / 1024**2
        time.sleep(2)
    return None, c.local.command("collStats", "oplog.rs")["size"] / 1024**2


def p7(exe, root):
    a = Mongod(exe, root / "p7a", 27119, "probe-ret0", oplog_mb=990, retention_h=0).start()
    try:
        secs, size = _overfill(a.client(), 300)
    finally:
        a.stop()
    record("P7a", secs is not None,
           f"retention 0 h, 990 MB oplog, 1.3 GB written: old entries "
           + (f"dropped after {secs:.0f} s -> a chain gap is detectable by comparing the oldest oplog ts" if secs is not None
              else "were NOT dropped within 300 s") + f" (oplog {size:.0f} MB)")
    # Same load with a 1 h minimum retention; watched for longer than truncation took above
    wait = max(120, (secs or 0) * 3)
    b = Mongod(exe, root / "p7b", 27119, "probe-ret1", oplog_mb=990, retention_h=1).start()
    try:
        secs_b, size_b = _overfill(b.client(), wait)
    finally:
        b.stop()
    conclusive = secs is not None
    record("P7b", conclusive and secs_b is None and size_b > 990,
           f"retention 1 h, same load, watched {wait:.0f} s: entries "
           + ("kept" if secs_b is None else f"dropped after {secs_b:.0f} s")
           + f"; oplog grew to {size_b:.0f} MB past its 990 MB limit"
           + ("" if conclusive else " (inconclusive: truncation never happened in P7a either)"))


def p9(src):
    """A simulated busy day; sizes follow the real documents of each module."""
    c = src.client()
    db = c["cctv_nexus_day"]
    before = c.local.command("collStats", "oplog.rs")["size"]
    t0 = time.time()
    for i in range(300):
        db.logs.insert_one({"id": f"l{i}", "date": "2026-11-09", "shift": "Day", "message": "x" * 400, "location": "Pit 3", "created_by": "op1"})
    for i in range(10):
        db.incidents.insert_one({"id": f"i{i}", "subject": "s" * 100, "details": "d" * 1500, "images": ["f"] * 4})
    cash = {"id": "cc", "tables": [{"game_code": "AR", "table_no": t, "float_qty": {str(d): 10 for d in range(12)},
                                    "close": {str(d): 3 for d in range(12)}} for t in range(40)], "notes": ""}
    db.cash_counts.insert_one(cash)
    for i in range(1500):  # live editing: one field per keystroke batch
        db.cash_counts.update_one({"id": "cc"}, {"$set": {f"tables.{i % 40}.close.{i % 12}": i}})
    db.tip_counts.insert_one({"id": "tc", "rows": [{"n": j, "v": 0} for j in range(150)]})
    for i in range(200):
        db.tip_counts.update_one({"id": "tc"}, {"$set": {f"rows.{i % 150}.v": i}})
    for i in range(50):
        db.files.insert_one({"id": f"f{i}", "storage_path": f"cctv-nexus/uploads/u/{i:032d}.jpg", "original_filename": "IMG_0001.jpg",
                             "content_type": "image/jpeg", "size": 2_000_000, "is_deleted": False, "uploaded_by": "op1", "created_at": "2026-11-09T10:00:00"})
    for i in range(500):
        db.audit_logs.insert_one({"id": f"a{i}", "entity": "incident", "action": "update", "username": "op1",
                                  "label": "#12 · 2026-11-09", "changes": [{"field": "details", "old": "o" * 80, "new": "n" * 80}]})
    for i in range(30):
        db.manager_shifts.update_one({"month": "2026-11"}, {"$set": {f"entries.m1.{i:02d}": {"in": "20:00", "out": "04:00"}}}, upsert=True)
    after = c.local.command("collStats", "oplog.rs")["size"]
    per_day = after - before
    days = (5 * 1024**3) / per_day
    record("P9", days >= 7,
           f"simulated day ({time.time() - t0:.0f} s): oplog +{per_day / 1024**2:.2f} MB/day "
           f"-> 5 GiB holds ~{days:,.0f} days of history (target >= 7 days, guaranteed separately by the 168 h minimum retention)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    here = Path(__file__).resolve().parents[2]
    ap.add_argument("--mongod", default=str(here / ".local" / "mongodb" / "bin" / ("mongod.exe" if os.name == "nt" else "mongod")))
    ap.add_argument("--tools", default=str(here / ".local" / "mongodb-tools" / "bin"))
    ap.add_argument("--workdir", default=str(here / ".local" / "probe"))
    ap.add_argument("--skip-truncation", action="store_true", help="skip P7 (writes ~2.6 GB)")
    a = ap.parse_args()
    tools = ToolDir(a.tools)
    root = Path(a.workdir)
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)
    work = Path(tempfile.mkdtemp(prefix="dumps_", dir=root))

    ver = run([a.mongod, "--version"])[1].splitlines()[0]
    tver = run([tools / "mongodump", "--version"])[1].splitlines()[0]
    log(f"{ver} | {tver}")
    src = Mongod(a.mongod, root, 27118, "probe-src").start()
    dst = Mongod(a.mongod, root, 27117, "probe-dst").start()
    try:
        seed_padding(src.client())
        p1(tools, src, work)
        next_n = p2(tools, src, work)
        writer, t_full = p3(tools, src, dst, work, next_n)
        t_chain = p4_p5(tools, src, dst, work, writer, t_full)
        p6(tools, src, work)
        p8(tools, src, dst, work, t_chain)
        p9(src)
    finally:
        src.stop()
        dst.stop()
    if not a.skip_truncation:
        p7(a.mongod, root)

    report = {"mongod": ver, "tools": tver, "platform": sys.platform, "results": RESULTS}
    (root / "report.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    failed = [r for r in RESULTS if r["result"] != "PASS"]
    log(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed. Report: {root / 'report.json'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
