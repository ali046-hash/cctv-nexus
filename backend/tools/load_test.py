"""Load test for CCTV Nexus.

Simulates N users working in the application (with think time between actions) while a PDF
worker and a backup worker run in the background, then reports the average, 95th percentile and
largest response time for every request type, plus the server's memory and CPU during the run.

Run against a TEST instance only: it creates records.

    python tools/load_test.py --base http://127.0.0.1:8002 --user admin --password <pw> \
        --users 20 --seconds 120 --server-pid <pid of the uvicorn process> --out report.json

Times are measured on the client, so they include the network and the browser-independent
request handling. Think time (1-3 s) stands for a person reading and typing between actions.
"""
import argparse
import json
import random
import statistics
import subprocess
import sys
import threading
import time
from datetime import date

import requests

LOCK = threading.Lock()
RESULTS: dict = {}
STOP = threading.Event()


def record(name: str, ms: float, ok: bool):
    with LOCK:
        RESULTS.setdefault(name, {"ms": [], "errors": 0})
        RESULTS[name]["ms"].append(ms)
        if not ok:
            RESULTS[name]["errors"] += 1


def p95(values):
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(round(0.95 * (len(ordered) - 1))))]


def timed(name, fn):
    t0 = time.perf_counter()
    try:
        r = fn()
        ok = r.status_code < 400
    except Exception:
        ok = False
    record(name, (time.perf_counter() - t0) * 1000, ok)
    return ok


def process_sample(pid: int):
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             f"$p = Get-Process -Id {pid}; \"$($p.WorkingSet64) $($p.CPU)\""],
            capture_output=True, text=True, timeout=20)
        ws, cpu = out.stdout.split()
        return int(ws), float(cpu.replace(",", "."))
    except Exception:
        return None


def user_loop(base, token, ids, rng, think):
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {token}"
    month = date.today().strftime("%Y-%m")
    year = date.today().strftime("%Y")
    actions = [
        ("incidents (month)", 4, lambda: s.get(f"{base}/api/incidents?month={month}")),
        ("cash counts (month)", 2, lambda: s.get(f"{base}/api/cashcounts?month={month}")),
        ("CCTV log page", 3, lambda: s.get(f"{base}/api/logs?category=casino&limit=100&skip=0")),
        ("CCTV log search", 2, lambda: s.get(f"{base}/api/logs?category=casino&q=Test")),
        ("CCTV log create", 1, lambda: s.post(f"{base}/api/logs", json={
            "date": date.today().isoformat(), "message": "Yük testi kaydı", "category": "casino", "shift": "Day"})),
        ("blacklist page", 2, lambda: s.get(f"{base}/api/blacklist?limit=100")),
        ("audit page", 1, lambda: s.get(f"{base}/api/audit-logs?limit=100")),
        ("lookups", 2, lambda: s.get(f"{base}/api/lookups")),
        ("manager roster", 1, lambda: s.get(f"{base}/api/manager-shifts/{month}")),
        ("incident detail", 2, lambda: s.get(f"{base}/api/incidents/{ids['incident']}")),
        ("photo preview", 2, lambda: s.get(f"{base}/api/uploads/{ids['photo']}?size=thumb")),
        ("incident statistics", 1, lambda: s.get(f"{base}/api/stats/incidents?year={year}")),
        ("player visit (month)", 1, lambda: s.get(f"{base}/api/visitors?month={month}")),
    ]
    names = [a[0] for a in actions]
    weights = [a[1] for a in actions]
    fns = {a[0]: a[2] for a in actions}
    while not STOP.is_set():
        name = rng.choices(names, weights=weights)[0]
        timed(name, fns[name])
        time.sleep(rng.uniform(*think))


def pdf_worker(base, token, ids):
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {token}"
    month = date.today().strftime("%Y-%m")
    while not STOP.is_set():
        timed("PDF: incident report", lambda: s.get(f"{base}/api/incidents/{ids['incident']}/excel"))
        timed("PDF: monthly incidents", lambda: s.get(f"{base}/api/incidents/monthly-excel?month={month}"))
        STOP.wait(20)


def backup_worker(base, token):
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {token}"
    while not STOP.is_set():
        timed("backup: create", lambda: s.post(f"{base}/api/backups"))
        STOP.wait(60)


def memory_worker(pid, samples):
    while not STOP.is_set():
        sample = process_sample(pid)
        if sample:
            samples.append((time.time(), sample[0], sample[1]))
        STOP.wait(5)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", required=True)
    ap.add_argument("--user", default="admin")
    ap.add_argument("--password", required=True)
    ap.add_argument("--users", type=int, default=20)
    ap.add_argument("--seconds", type=int, default=120)
    ap.add_argument("--think-min", type=float, default=1.0)
    ap.add_argument("--think-max", type=float, default=3.0)
    ap.add_argument("--server-pid", type=int)
    ap.add_argument("--out", default="load_test_report.json")
    a = ap.parse_args()

    base = a.base.rstrip("/")
    token = requests.post(f"{base}/api/auth/login", json={"username": a.user, "password": a.password}).json()["token"]
    h = {"Authorization": f"Bearer {token}"}
    incident = requests.get(f"{base}/api/incidents?month={date.today().strftime('%Y-%m')}", headers=h).json()
    photo_id = None
    for inc in incident:
        for pid_ in inc.get("images") or []:
            photo_id = pid_
            break
        if photo_id:
            break
    if not incident or not photo_id:
        sys.exit("The test instance needs at least one incident with a photo (see the seed step).")
    ids = {"incident": incident[0]["id"], "photo": photo_id}

    rng_seed = 20261110
    samples: list = []
    threads = [threading.Thread(target=user_loop, args=(base, token, ids, random.Random(rng_seed + i), (a.think_min, a.think_max)), daemon=True)
               for i in range(a.users)]
    threads += [threading.Thread(target=pdf_worker, args=(base, token, ids), daemon=True),
                threading.Thread(target=backup_worker, args=(base, token), daemon=True)]
    if a.server_pid:
        threads.append(threading.Thread(target=memory_worker, args=(a.server_pid, samples), daemon=True))
    start_cpu = process_sample(a.server_pid) if a.server_pid else None
    t_start = time.time()
    for t in threads:
        t.start()
    time.sleep(a.seconds)
    STOP.set()
    for t in threads:
        t.join(timeout=60)
    elapsed = time.time() - t_start
    end_cpu = process_sample(a.server_pid) if a.server_pid else None

    rows = []
    for name, d in sorted(RESULTS.items()):
        ms = d["ms"]
        rows.append({"request": name, "count": len(ms), "errors": d["errors"],
                     "avg_ms": round(statistics.mean(ms), 1), "p95_ms": round(p95(ms), 1), "max_ms": round(max(ms), 1)})
    interactive = [v for k, d in RESULTS.items() if not k.startswith(("PDF", "backup")) for v in d["ms"]]
    summary = {
        "users": a.users, "seconds": round(elapsed), "requests": sum(len(d["ms"]) for d in RESULTS.values()),
        "interactive": {"count": len(interactive), "avg_ms": round(statistics.mean(interactive), 1) if interactive else 0,
                        "p95_ms": round(p95(interactive), 1), "max_ms": round(max(interactive), 1) if interactive else 0},
        "rows": rows,
    }
    if samples:
        mem = [s[1] for s in samples]
        summary["memory_mb"] = {"start": round(samples[0][1] / 2**20, 1), "end": round(samples[-1][1] / 2**20, 1),
                                "peak": round(max(mem) / 2**20, 1), "samples": len(samples)}
    if start_cpu and end_cpu:
        cpu_s = end_cpu[1] - start_cpu[1]
        summary["cpu_percent_of_one_core"] = round(100 * cpu_s / elapsed, 1)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=1)
    print(f"{'request':26} {'count':>6} {'err':>4} {'avg ms':>8} {'p95 ms':>8} {'max ms':>8}")
    for r in rows:
        print(f"{r['request']:26} {r['count']:>6} {r['errors']:>4} {r['avg_ms']:>8} {r['p95_ms']:>8} {r['max_ms']:>8}")
    print("interactive (excluding PDF and backup):", summary["interactive"])
    if "memory_mb" in summary:
        print("server memory MB:", summary["memory_mb"])
    if "cpu_percent_of_one_core" in summary:
        print("server CPU % of one core (avg):", summary["cpu_percent_of_one_core"])
    print("report:", a.out)


if __name__ == "__main__":
    main()
