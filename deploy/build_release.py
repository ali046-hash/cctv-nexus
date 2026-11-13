"""Builds the CCTV NEXUS release folder that the installer copies to the server.

    backend\\.venv\\Scripts\\python.exe deploy\\build_release.py [--zip]

Result: dist\\CCTV-NEXUS-<version>\\, everything the server needs without internet:

    app\\backend            the application (no tests, no development tools, no .env, no data)
    app\\frontend\\build     the web interface (`npm run build` must have been run)
    runtime\\python         Python 3.12 with exactly the packages of backend/requirements.txt
    runtime\\mongodb        mongod.exe (MongoDB Community Server 7.0) and its licence files
    runtime\\mongodb-tools  mongodump.exe / mongorestore.exe and their licence files
    service                CCTVNexusService.exe, compiled here from its source (also included)
    install                install.ps1, uninstall.ps1, verify.ps1, rollback-version.ps1, firewall.ps1
    linux                  systemd units for an Ubuntu server
    docs                   manuals (Turkish)
    VERSION, release.json, SHA256SUMS.txt

Only this repository and this computer are read; nothing is downloaded.
"""
import argparse
import ast
import hashlib
import importlib.metadata as md
import json
import os
import re
import shutil
import subprocess
import sys
import sysconfig
import zipfile
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
BACKEND = REPO / "backend"
DIST = REPO / "dist"
CSC = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Microsoft.NET" / "Framework64" / "v4.0.30319" / "csc.exe"

def find_git():
    """git on PATH, else the newest one that GitHub Desktop brings along (no user-specific path in the code)."""
    found = shutil.which("git")
    if found:
        return found
    desktop = Path(os.environ.get("LOCALAPPDATA", "")) / "GitHubDesktop"
    version = lambda p: [int(x) for x in re.findall(r"\d+", p.parts[-6])]  # app-3.6.11
    candidates = sorted(desktop.glob("app-*/resources/app/git/cmd/git.exe"), key=version)
    return str(candidates[-1]) if candidates else None


BACKEND_FILES_EXCLUDED = {".env", "pytest.ini", "requirements-dev.txt"}
BACKEND_DIRS_EXCLUDED = {"tests", "storage", "backup-sets", ".venv", "__pycache__", ".pytest_cache", "backups"}
# Administration tools that belong on the server; test drills, load tests and the licence issuer stay out
TOOLS_INCLUDED = {"backup_cli.py", "sessions_admin.py", "mongo_auth_setup.py", "mongo_replset.py", "service_setup.py",
                  "fetch_photos.py"}
PYTHON_DIRS_EXCLUDED = {"Lib/site-packages", "Lib/test", "Lib/idlelib", "Lib/tkinter", "Lib/turtledemo", "Lib/ensurepip",
                        "tcl", "Tools", "Doc", "Scripts", "include", "libs"}
PYTHON_FILES_EXCLUDED = {"DLLs/_tkinter.pyd", "DLLs/tcl86t.dll", "DLLs/tk86t.dll", "NEWS.txt"}
MONGO_TOOLS = ("mongodump.exe", "mongorestore.exe")
DOCS = ("kullanici-rehberi.md", "kurulum-windows.md", "yedekleme.md", "oturum-guvenligi.md", "mongodb-kimlik-dogrulama.md")


def log(msg: str):
    print(msg, flush=True)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def rel_posix(path: Path, root: Path) -> str:
    return str(path.relative_to(root)).replace("\\", "/")


def copy_file(src: Path, dst: Path):
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)


def version() -> str:
    text = (BACKEND / "version.py").read_text(encoding="utf-8")
    return re.search(r'VERSION\s*=\s*"([^"]+)"', text).group(1)


# ---------------- application ----------------

def copy_backend(out: Path):
    target = out / "app" / "backend"
    for p in BACKEND.iterdir():
        if p.is_file() and p.name not in BACKEND_FILES_EXCLUDED and (p.suffix in (".py", ".json", ".txt") or p.name == ".env.example"):
            copy_file(p, target / p.name)
    for folder in ("fonts", "assets"):
        for p in (BACKEND / folder).rglob("*"):
            if p.is_file():
                copy_file(p, target / folder / p.relative_to(BACKEND / folder))
    for name in sorted(TOOLS_INCLUDED):
        copy_file(BACKEND / "tools" / name, target / "tools" / name)


def copy_frontend(out: Path, build: Path) -> str:
    index = build / "index.html"
    if not index.is_file():
        raise SystemExit("frontend/build yok: önce `npm run build` çalıştırın.")
    for p in build.rglob("*"):
        if p.is_file() and not p.name.endswith(".map"):
            copy_file(p, out / "app" / "frontend" / "build" / p.relative_to(build))
    m = re.search(r"static/js/(main\.[0-9a-f]+\.js)", index.read_text(encoding="utf-8"))
    return m.group(1) if m else ""


# ---------------- Python runtime ----------------

def requirement_names(text: str) -> list[str]:
    names = []
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if line and not line.startswith("-"):
            names.append(re.match(r"[A-Za-z0-9._-]+", line).group(0))
    return names


def canonical(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def closure(top: list[str]) -> dict:
    """The installed distributions the requirements need, with their own requirements. A
    requirement that only applies to an extra is skipped; one with another marker is kept when it
    is installed (it was installed because the marker applied here)."""
    found, todo = {}, [canonical(n) for n in top]
    while todo:
        name = todo.pop()
        if name in found:
            continue
        try:
            dist = md.distribution(name)
        except md.PackageNotFoundError:
            if name in [canonical(n) for n in top]:
                raise SystemExit(f"requirements.txt paketi kurulu değil: {name}")
            continue
        found[name] = dist
        for req in dist.requires or []:
            if re.search(r"extra\s*==", req):
                continue
            todo.append(canonical(re.match(r"[A-Za-z0-9._-]+", req).group(0)))
    return found


def build_python(out: Path) -> dict:
    base = Path(sys.base_prefix)
    target = out / "runtime" / "python"
    for p in base.rglob("*"):
        rel = rel_posix(p, base)
        if any(rel == d or rel.startswith(d + "/") for d in PYTHON_DIRS_EXCLUDED) or rel in PYTHON_FILES_EXCLUDED:
            continue
        if p.is_file():
            copy_file(p, target / rel)
    site = Path(sysconfig.get_paths()["purelib"])
    dists = closure(requirement_names((BACKEND / "requirements.txt").read_text(encoding="utf-8")))
    packages = {}
    for name, dist in sorted(dists.items()):
        files = dist.files
        if not files:
            raise SystemExit(f"{name}: kurulu dosya listesi (RECORD) yok")
        for f in files:
            rel = str(f).replace("\\", "/")
            if rel.startswith(".."):
                continue  # console scripts of the development environment
            src = site / rel
            if src.is_file():
                copy_file(src, target / "Lib" / "site-packages" / rel)
        packages[dist.metadata["Name"]] = dist.version
    (target / "cctv-runtime.txt").write_text(
        "CCTV NEXUS Python ortamı\n" + f"Python {sys.version.split()[0]}\n" +
        "".join(f"{k}=={v}\n" for k, v in sorted(packages.items(), key=lambda kv: kv[0].lower())), encoding="utf-8")
    return {"python": sys.version.split()[0], "packages": packages}


def imported_modules(root: Path) -> set[str]:
    mods = set()
    for p in root.rglob("*.py"):
        tree = ast.parse(p.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                mods.add(node.module.split(".")[0])
    return mods


OTHER_PLATFORMS = {"fcntl", "pwd", "grp", "termios", "resource", "posix", "mongomock_motor", "__future__"}


def check_runtime(out: Path):
    """Every module the application imports exists in the runtime, and the app modules load."""
    py = out / "runtime" / "python" / "python.exe"
    app = out / "app" / "backend"
    local = {p.stem for p in app.rglob("*.py")}
    needed = sorted(imported_modules(app) - local - OTHER_PLATFORMS)
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    script = ("import importlib.util, sys, json; mods = json.loads(sys.argv[1]); "
              "missing = [m for m in mods if importlib.util.find_spec(m) is None]; print(json.dumps(missing))")
    r = subprocess.run([str(py), "-s", "-B", "-c", script, json.dumps(needed)], capture_output=True, text=True, cwd=str(app), env=env)
    missing = json.loads(r.stdout or "null") if r.returncode == 0 else None
    if missing is None or missing:
        raise SystemExit(f"Python ortamında eksik modüller: {missing or r.stderr}")
    env.update(MONGO_URL="mongodb://127.0.0.1:1/?serverSelectionTimeoutMS=100", DB_NAME="build_check",
               JWT_SECRET="x" * 48, STORAGE_DIR=str(out / "_check_storage"), CCTV_ENV_FILE=str(out / "_none.env"))
    code = "import sys; sys.path.insert(0, 'tools'); import server, run, backup_cli, service_setup, sessions_admin; print('ok')"
    r = subprocess.run([str(py), "-s", "-B", "-c", code], capture_output=True, text=True, cwd=str(app), env=env, timeout=120)
    shutil.rmtree(out / "_check_storage", ignore_errors=True)
    if "ok" not in r.stdout:
        raise SystemExit(f"Uygulama Python ortamında yüklenemedi:\n{r.stderr[-2000:]}")
    return needed


# ---------------- MongoDB, service host, scripts ----------------

def copy_mongodb(out: Path) -> dict:
    local = REPO / ".local"
    copy_file(local / "mongodb" / "bin" / "mongod.exe", out / "runtime" / "mongodb" / "bin" / "mongod.exe")
    with zipfile.ZipFile(local / "mongodb" / "mongodb.zip") as z:
        for info in z.infolist():
            name = info.filename.rsplit("/", 1)[-1]
            if name in ("LICENSE-Community.txt", "MPL-2", "README", "THIRD-PARTY-NOTICES") and not info.is_dir():
                (out / "runtime" / "mongodb" / name).write_bytes(z.read(info))
    tools = local / "mongodb-tools"
    for name in MONGO_TOOLS:
        copy_file(tools / "bin" / name, out / "runtime" / "mongodb-tools" / "bin" / name)
    for name in ("LICENSE.md", "README.md", "THIRD-PARTY-NOTICES"):
        if (tools / name).is_file():
            copy_file(tools / name, out / "runtime" / "mongodb-tools" / name)
    v = subprocess.run([str(out / "runtime" / "mongodb" / "bin" / "mongod.exe"), "--version"], capture_output=True, text=True)
    t = subprocess.run([str(out / "runtime" / "mongodb-tools" / "bin" / "mongodump.exe"), "--version"], capture_output=True, text=True)
    return {"mongod": (v.stdout.splitlines() or [""])[0], "mongodump": (t.stdout.splitlines() or [""])[0]}


def build_service(out: Path):
    src = REPO / "deploy" / "windows" / "service" / "CCTVNexusService.cs"
    target = out / "service"
    target.mkdir(parents=True, exist_ok=True)
    copy_file(src, target / src.name)
    r = subprocess.run([str(CSC), "/nologo", "/target:exe", "/platform:x64", "/optimize+", "/codepage:65001",
                        f"/out:{target / 'CCTVNexusService.exe'}", "/reference:System.ServiceProcess.dll", str(src)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(f"Hizmet programı derlenemedi:\n{r.stdout}\n{r.stderr}")


def copy_scripts(out: Path):
    """PowerShell 5.1 reads a script without a BOM in the ANSI code page; the Turkish texts need UTF-8 with BOM."""
    for p in (REPO / "deploy" / "windows" / "install").glob("*.ps1"):
        text = p.read_text(encoding="utf-8-sig")
        (out / "install").mkdir(parents=True, exist_ok=True)
        (out / "install" / p.name).write_text(text, encoding="utf-8-sig")
    for p in (REPO / "deploy" / "linux").glob("*"):
        if p.is_file():
            copy_file(p, out / "linux" / p.name)
    for name in DOCS:
        if (REPO / "docs" / name).is_file():
            copy_file(REPO / "docs" / name, out / "docs" / name)


def git_commit() -> str:
    git = find_git()
    if not git:
        return ""
    try:
        head = subprocess.run([git, "-C", str(REPO), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
        dirty = subprocess.run([git, "-C", str(REPO), "status", "--porcelain"], capture_output=True, text=True).stdout.strip()
        return head + ("+yerel-değişiklikler" if dirty else "")
    except OSError:
        return ""


def write_sums(out: Path) -> int:
    """Compiled Python files (.pyc) are left out: the installer creates them again."""
    files = sorted(p for p in out.rglob("*") if p.is_file() and p.name != "SHA256SUMS.txt" and p.suffix != ".pyc")
    lines = [f"{sha256(p)}  {rel_posix(p, out)}" for p in files]
    (out / "SHA256SUMS.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(files)


def main():
    ap = argparse.ArgumentParser(description="CCTV NEXUS release folder")
    ap.add_argument("--zip", action="store_true", help="also dist/CCTV-NEXUS-<version>.zip")
    ap.add_argument("--frontend-build", default=str(REPO / "frontend" / "build"),
                    help="built web UI to package (default frontend/build; a separate BUILD_PATH keeps the running app's UI untouched)")
    a = ap.parse_args()
    ver = version()
    out = DIST / f"CCTV-NEXUS-{ver}"
    if out.exists():
        if DIST not in out.parents:
            raise SystemExit("unexpected output folder")
        shutil.rmtree(out)
    log(f"CCTV NEXUS {ver} -> {out}")
    copy_backend(out)
    ui = copy_frontend(out, Path(a.frontend_build))
    log(f"  arayüz: {ui}")
    py = build_python(out)
    log(f"  Python {py['python']}, {len(py['packages'])} paket")
    mongo = copy_mongodb(out)
    log(f"  {mongo['mongod']} / {mongo['mongodump']}")
    build_service(out)
    log("  hizmet programı derlendi")
    copy_scripts(out)
    needed = check_runtime(out)
    log(f"  Python ortamı denetlendi: uygulamanın {len(needed)} dış modülü mevcut, uygulama yükleniyor")
    (out / "VERSION").write_text(ver + "\n", encoding="utf-8")
    release = {"version": ver, "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "source": git_commit(), "frontend_bundle": ui, **py, **mongo}
    (out / "release.json").write_text(json.dumps(release, ensure_ascii=False, indent=1), encoding="utf-8")
    n = write_sums(out)
    size = sum(p.stat().st_size for p in out.rglob("*") if p.is_file())
    log(f"  {n} dosya, {size / 1024 / 1024:.1f} MB; SHA256SUMS.txt yazıldı")
    if a.zip:
        archive = DIST / f"CCTV-NEXUS-{ver}.zip"
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            for p in sorted(out.rglob("*")):
                if p.is_file():
                    z.write(p, f"CCTV-NEXUS-{ver}/{rel_posix(p, out)}")
        log(f"  {archive.name}: {archive.stat().st_size / 1024 / 1024:.1f} MB, SHA-256 {sha256(archive)}")


if __name__ == "__main__":
    main()
