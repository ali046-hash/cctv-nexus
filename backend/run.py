"""Starts CCTV Nexus (API + web UI).

    python run.py

Settings come from the file named in CCTV_ENV_FILE (the installed Windows service passes
C:\\ProgramData\\CCTV NEXUS\\config\\app.env), otherwise from backend/.env.

Used as-is by the Windows service host and the Linux systemd unit. HOST/PORT decide where
the LAN reaches the app (e.g. PORT=80 -> http://192.168.1.50). Always a single worker:
live Cash Count sessions are kept in memory.

Before the server starts it waits until MongoDB accepts writes: after a reboot the database
service may still be starting. The Windows service host asks for a graceful stop by setting
the event named in CCTV_STOP_EVENT; systemd and Ctrl+C send a signal instead.

Exit codes: 0 stopped on request, 3 could not start (database not ready, port in use, ...).
"""
import logging
import os
import sys
import threading
import time
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
ENV_FILE = Path(os.environ.get("CCTV_ENV_FILE") or ROOT / ".env")
load_dotenv(ENV_FILE)

STARTUP_FAILURE = 3
log = logging.getLogger("cctv.run")


def wait_for_database(url: str, timeout: float, stop: threading.Event, client_factory=None) -> bool:
    """True once MongoDB accepts writes (the replica set has a primary). False when `timeout`
    seconds pass first or a stop is requested. The address is never logged: it may hold a password."""
    if not url or url.startswith("mongomock://"):
        return True
    if client_factory is None:
        from pymongo import MongoClient

        def client_factory():
            return MongoClient(url, serverSelectionTimeoutMS=2000, connectTimeoutMS=2000, appname="cctv-run")
    from pymongo.errors import PyMongoError

    deadline = time.monotonic() + timeout
    client = client_factory()
    last, announced = "", False
    try:
        while not stop.is_set():
            try:
                if client.admin.command("hello").get("isWritablePrimary"):
                    if announced:
                        log.info("MongoDB is ready")
                    return True
                last = "no primary yet"
            except PyMongoError as e:
                last = (str(e).splitlines() or [type(e).__name__])[0][:200]
            if not announced:
                log.info("Waiting for MongoDB (up to %d s): %s", timeout, last)
                announced = True
            if time.monotonic() >= deadline:
                log.error("MongoDB did not become ready within %d s: %s", timeout, last)
                return False
            stop.wait(2)
        return False
    finally:
        client.close()


def watch_stop_event(name: str, on_stop) -> bool:
    """Windows: calls on_stop() once the service host sets the named event."""
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenEventW.restype = wintypes.HANDLE
    k32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    k32.WaitForSingleObject.restype = wintypes.DWORD
    k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    synchronize = 0x00100000
    handle = k32.OpenEventW(synchronize, False, name)
    if not handle:
        log.warning("Stop event not found (error %s); the service stops the app by force", ctypes.get_last_error())
        return False

    def wait():
        k32.WaitForSingleObject(handle, 0xFFFFFFFF)
        log.info("Stop requested by the service")
        on_stop()

    threading.Thread(target=wait, name="stop-event", daemon=True).start()
    return True


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s:%(name)s:%(message)s")
    import uvicorn

    stop = threading.Event()
    holder = {}

    def request_stop():
        stop.set()
        if "server" in holder:
            holder["server"].should_exit = True

    name = os.environ.get("CCTV_STOP_EVENT")
    if name and os.name == "nt":
        watch_stop_event(name, request_stop)
    log.info("Settings: %s", ENV_FILE)
    if not wait_for_database(os.environ.get("MONGO_URL", ""), float(os.environ.get("DB_WAIT_SEC") or 180), stop):
        return 0 if stop.is_set() else STARTUP_FAILURE

    sys.path.insert(0, str(ROOT))
    config = uvicorn.Config(
        "server:app",
        host=os.environ.get("HOST", "0.0.0.0"),
        port=int(os.environ.get("PORT", "8001")),
        workers=1,
        # HTTPS stays off until the IT certificate decision; set both paths to enable it
        ssl_certfile=os.environ.get("SSL_CERTFILE") or None,
        ssl_keyfile=os.environ.get("SSL_KEYFILE") or None,
        log_level=os.environ.get("LOG_LEVEL", "info"),
        timeout_graceful_shutdown=10,
    )
    server = uvicorn.Server(config)
    holder["server"] = server
    if stop.is_set():
        return 0
    server.run()
    if not server.started:
        return 0 if stop.is_set() else STARTUP_FAILURE
    return 0


if __name__ == "__main__":
    sys.exit(main())
