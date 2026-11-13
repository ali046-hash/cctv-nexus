"""Initialises a single-node MongoDB replica set and reports its oplog settings.

    python tools/mongo_replset.py init   --port 27017 --name rs0
    python tools/mongo_replset.py status --port 27017

The replica set is needed for consistent point-in-time backups (mongodump --oplog)
and for incremental backups read from the oplog. Data already in the database is
not touched. Safe to run again: an initialised set is left as it is.
"""
import argparse
import sys
import time

from pymongo import MongoClient
from pymongo.errors import OperationFailure


def _client(port: int) -> MongoClient:
    return MongoClient(f"mongodb://127.0.0.1:{port}/?directConnection=true", serverSelectionTimeoutMS=5000)


def init(port: int, name: str) -> int:
    c = _client(port)
    try:
        st = c.admin.command("replSetGetStatus")
        print(f"already initialised: set={st['set']}")
        return 0
    except OperationFailure as e:
        if e.code not in (94, 93):  # NotYetInitialized / InvalidReplicaSetConfig
            raise
    cfg = {"_id": name, "members": [{"_id": 0, "host": f"127.0.0.1:{port}"}]}
    c.admin.command("replSetInitiate", cfg)
    for _ in range(60):
        if c.admin.command("hello").get("isWritablePrimary"):
            print(f"initialised: set={name}, primary=127.0.0.1:{port}")
            return 0
        time.sleep(0.5)
    print("replica set did not become primary within 30 s")
    return 1


def status(port: int) -> int:
    c = _client(port)
    hello = c.admin.command("hello")
    opts = c.admin.command("getCmdLineOpts")["parsed"]
    retention = opts.get("storage", {}).get("oplogMinRetentionHours", "not set")
    stats = c.local.command("collStats", "oplog.rs")
    first = c.local["oplog.rs"].find().sort("$natural", 1).limit(1).next()
    last = c.local["oplog.rs"].find().sort("$natural", -1).limit(1).next()
    print(f"set name             : {hello.get('setName')}")
    print(f"primary              : {hello.get('isWritablePrimary')}")
    print(f"bind address         : {opts.get('net', {}).get('bindIp')}")
    print(f"oplog max size       : {stats['maxSize'] / 1024**3:.2f} GiB ({stats['maxSize']} bytes)")
    print(f"oplog used           : {stats['size'] / 1024**2:.2f} MiB, {stats['count']} entries")
    print(f"min retention (hours): {retention}")
    print(f"oplog window         : {first['ts'].as_datetime()} -> {last['ts'].as_datetime()}")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["init", "status"])
    ap.add_argument("--port", type=int, default=27017)
    ap.add_argument("--name", default="rs0")
    a = ap.parse_args()
    sys.exit(init(a.port, a.name) if a.cmd == "init" else status(a.port))
