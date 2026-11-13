"""CCTV Nexus backups: weekly full + daily incremental, photo vault, NAS and offline copies.

    python tools/backup_cli.py run           the daily scheduled task: a full backup on the weekly day
                                             (or when the chain cannot continue), otherwise an incremental;
                                             then the NAS copy; on full days also a restore drill
    python tools/backup_cli.py full
    python tools/backup_cli.py incremental
    python tools/backup_cli.py status [--json]
    python tools/backup_cli.py audit [--root PATH]   the audit trail against the anchors kept in the backups
    python tools/backup_cli.py verify [--root PATH] [--deep-photos]
    python tools/backup_cli.py drill [--chain ID]
    python tools/backup_cli.py sync [--to PATH] [--deep]
    python tools/backup_cli.py offline --to PATH
    python tools/backup_cli.py target-check --to PATH [--prepare] [--label NAME]
                                             is a USB disk / NAS folder fit for the copies? (--prepare: first use)
    python tools/backup_cli.py restore --chain ID [--until "2026-11-15 14:30"] --to-uri URI --to-db NAME
                                       --mode empty|replace [--photos-to DIR] --yes

Settings come from backend/.env (MONGO_URL, DB_NAME, STORAGE_DIR) and, optionally, a separate file
given with --env-file: BACKUP_MONGO_URL (the backup user's connection, password included),
BACKUP_SETS_DIR, BACKUP_MIRROR_DIR (NAS folder), MONGO_TOOLS_DIR, MONGOD_PATH,
BACKUP_FULL_WEEKDAY (0 = Monday ... 6 = Sunday, default 6), BACKUP_TIMEZONE.
Exit codes: 0 everything fine, 1 the backup/restore failed, 2 the backup is fine but a copy or check failed.
"""
import argparse
import json
import os
import socket
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from dotenv import load_dotenv  # noqa: E402

import backup_sets as bs  # noqa: E402


def _log(cfg: bs.Config, command: str, ok: bool, summary: str):
    folder = cfg.root / "logs"
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / f"backup-{bs.utcnow():%Y-%m}.log", "a", encoding="utf-8") as f:
        f.write(f"{bs.iso(bs.utcnow())}\t{command}\t{'OK' if ok else 'HATA'}\t{bs.mask_uri(summary)}\n")


def _out(obj, as_json: bool, text: str):
    print(json.dumps(obj, ensure_ascii=False, indent=1, default=str) if as_json else text)


EVENT_SOURCE = "CCTV NEXUS Yedek"


def _alert(level: str, text: str) -> bool:
    """Leaves the problem where IT staff and monitoring tools look: the Windows Application event
    log (source "CCTV NEXUS Yedek", or BACKUP_EVENT_SOURCE for a second installation such as the
    test one; event 100 = error, 101 = warning) or the Linux system log (tag cctv-backup).
    Writing a new event source needs administrator rights, which the scheduled task (SYSTEM) has.
    Never fails the run itself."""
    text = bs.mask_uri(text)[:900]
    if (os.environ.get("BACKUP_ALERTS") or "").lower() == "off":  # tests and drills
        return False
    try:
        if os.name == "nt":
            source = (os.environ.get("BACKUP_EVENT_SOURCE") or "").strip() or EVENT_SOURCE
            cmd = ["eventcreate", "/L", "APPLICATION", "/T", "ERROR" if level == "error" else "WARNING",
                   "/SO", source, "/ID", "100" if level == "error" else "101", "/D", text]
        else:
            cmd = ["logger", "-t", "cctv-backup", "-p", "user.err" if level == "error" else "user.warning", text]
        return subprocess.run(cmd, capture_output=True, timeout=30).returncode == 0
    except Exception:
        return False


def _step_text(m: dict) -> str:
    ph = m.get("photos") or {}
    dig = "kayıtlı" if m.get("digest") else f"YOK ({m.get('digest_error', '')[:80]})"
    head = (f"tam yedek {m['chain']}" + (f" ({m['reason']})" if m.get("reason") else "") if m["kind"] == "full"
            else f"artımlı yedek {m['chain']}/{m['step']:04d}: {m['entries']} değişiklik")
    vc = m.get("vault_check")
    vault = f"; kasa kontrolü: {vc['ok']}/{vc['files']} sağlam, {vc['damaged']} bozuk, {vc['missing']} eksik, {vc['healed']} onarıldı" if vc else ""
    return (f"{head}; an {m['ts_iso']}; {m['size'] / 1024 / 1024:.2f} MB; {m['seconds']} sn; içerik özeti {dig}; "
            f"fotoğraf: {ph.get('copied', 0)} yeni kopyalandı, {ph.get('already_in_vault', 0)} zaten kasada, "
            f"{ph.get('missing_on_server', 0)} sunucuda yok, {ph.get('changed_since_upload_count', 0)} yüklemeden sonra değişmiş{vault}")


def _parse_until(text: str | None, cfg: bs.Config) -> datetime | None:
    if not text:
        return None
    dt = datetime.fromisoformat(text.strip().replace(" ", "T"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=cfg.tz)
    return dt.astimezone(timezone.utc)


def cmd_backup(cfg, a, kind):
    if kind == "full":
        m = bs.run_full(cfg, "elle başlatıldı")
    elif kind == "incremental":
        m = bs.run_incremental(cfg)
    else:
        m = bs.run_scheduled(cfg)
    _log(cfg, kind, True, _step_text(m))
    _out(m, a.json, _step_text(m))
    code = 0
    if kind == "run":
        code = max(code, cmd_audit(cfg, a, quiet=a.json))
        if cfg.nas_dir:
            # Every copied file is always read back; the whole NAS copy (every photo) is re-read
            # on the first full backup of each month, as it grows with the photo archive.
            monthly = m["kind"] == "full" and bs.utcnow().astimezone(cfg.tz).day <= 7
            code = max(code, cmd_sync(cfg, a, target=cfg.nas_dir, deep=monthly, quiet=a.json))
        if m["kind"] == "full" and cfg.mongod:
            code = max(code, cmd_drill(cfg, a, quiet=a.json))
        problems = bs.summary(cfg).get("problems") or []
        if problems:
            _alert("warning", "Yedekleme tamamlandı ama sorun var: " + " | ".join(problems))
    return code


def cmd_sync(cfg, a, target=None, deep=None, label="nas", quiet=False):
    target = Path(target or getattr(a, "to", None) or cfg.nas_dir or "")
    if not str(target) or str(target) == ".":
        print("Hedef klasör yok: --to verin veya BACKUP_MIRROR_DIR ayarlayın.")
        return 2
    deep = getattr(a, "deep", False) if deep is None else deep
    key = "last_offline" if label == "offline" else "last_sync"
    try:
        with bs.RunLock(cfg.root):
            rep = bs.sync_copy(cfg.root, target, deep=deep or label == "offline", label=label,
                               allow_same_volume=os.environ.get("BACKUP_ALLOW_SAME_VOLUME") == "1")  # drills only
    except Exception as e:
        bs.save_state(cfg.root, **{key: {"target": str(target), "at": bs.iso(bs.utcnow()), "ok": False, "error": str(e)[:300]}})
        _log(cfg, label, False, str(e))
        _alert("warning", f"{'Çevrimdışı' if label == 'offline' else 'NAS'} kopyası başarısız: {e}")
        print(f"{label}: BAŞARISIZ: {e}")
        return 2
    record = {"target": str(target), "at": rep["at"], "ok": rep["ok"], "copied": rep["copied"],
              "bytes": rep["bytes"], "failed": len(rep["failed"]), "seconds": rep["seconds"], "disk": rep.get("disk")}
    changes = {key: record}
    if label == "offline" and rep.get("disk"):  # rotating disks: when each one last got a copy
        disks = bs.load_state(cfg.root).get("offline_disks") or {}
        disks[rep["disk"]["id"]] = {"label": rep["disk"].get("label"), "at": rep["at"], "ok": rep["ok"]}
        changes["offline_disks"] = disks
    bs.save_state(cfg.root, **changes)
    text = (f"{label}: {rep['copied']} dosya kopyalandı ({rep['bytes'] / 1024 / 1024:.1f} MB) ve geri okunarak doğrulandı, "
            f"{rep['already_there']} zaten vardı, {len(rep['failed'])} hatalı, {len(rep['source_problems'])} kaynak sorunu; "
            f"{rep['seconds']} sn" + (f"; disk doluluğu %{rep['capacity']['used_pct']}" if rep.get("capacity") and "used_pct" in rep["capacity"] else ""))
    _log(cfg, label, rep["ok"], text)
    if not quiet:
        _out(rep, getattr(a, "json", False), text)
    return 0 if rep["ok"] else 2


def cmd_drill(cfg, a, quiet=False):
    try:
        with bs.RunLock(cfg.root):
            rep = bs.drill(cfg, getattr(a, "chain", None))
    except Exception as e:
        bs.save_state(cfg.root, last_drill={"at": bs.iso(bs.utcnow()), "ok": False, "error": str(e)[:300]})
        _log(cfg, "drill", False, str(e))
        _alert("error", f"Geri yükleme tatbikatı yapılamadı: {e}")
        print(f"tatbikat: BAŞARISIZ: {e}")
        return 2
    if not rep["ok"]:
        _alert("error", f"Geri yükleme tatbikatı BAŞARISIZ: {rep['chain']} zinciri birebir geri yüklenemedi")
    steps = rep["steps"]
    good = sum(1 for s in steps if s["digest"]["ok"])
    lay = sum(1 for s in steps if (s.get("layout") or {}).get("ok"))
    auth = (steps[0].get("auth") or {}) if steps else {}
    text = (f"geri yükleme tatbikatı {rep['chain']}: {good}/{len(steps)} adımda kayıtlar, {lay}/{len(steps)} adımda "
            f"koleksiyon ve indeks yapısı birebir aynı"
            + (f"; veritabanı kullanıcıları {'aynı' if auth.get('ok') else 'FARKLI'} ({auth.get('users', 0)})" if auth.get("ok") is not None else "")
            + "; "
            f"fotoğraf kasası {rep['photos']['ok']}/{rep['photos']['files']} sağlam"
            f"{' (rastgele örneklem)' if rep['photos'].get('sampled') else ''}; {rep['seconds']} sn; "
            + ("BAŞARILI" if rep["ok"] else "BAŞARISIZ"))
    _log(cfg, "drill", rep["ok"], text)
    if not quiet:
        _out(rep, getattr(a, "json", False), text)
    return 0 if rep["ok"] else 2


def cmd_verify(cfg, a):
    rep = bs.verify_root(Path(a.root) if a.root else cfg.root, deep=True, deep_photos=a.deep_photos)
    text = (f"{rep['root']}: {len(rep['chains'])} zincir, fotoğraf {rep['photos']['ok']}/{rep['photos']['files']} sağlam "
            f"({'SHA-256' if a.deep_photos else 'boyut'} kontrolü); " + ("SORUN YOK" if rep["ok"] else "SORUNLAR: " + "; ".join(rep["problems"][:10])))
    _out(rep, a.json, text)
    return 0 if rep["ok"] else 1


def cmd_audit(cfg, a, quiet=False):
    rep = bs.check_audit_anchors(cfg, Path(a.root) if getattr(a, "root", None) else None)
    ch = rep["chain"]
    text = (f"denetim kaydı: zincir {'geçerli' if ch['ok'] else 'BOZUK (' + str(ch.get('problem')) + ', sıra ' + str(ch.get('at_seq')) + ')'}"
            f" ({ch.get('checked', 0)} kayıt); yedeklerdeki {rep['anchors']} çapadan {rep['mismatched_count']} tanesi tutmuyor"
            + ("" if rep["ok"] else " -> DENETİM KAYDI SONRADAN DEĞİŞTİRİLMİŞ OLABİLİR"))
    _log(cfg, "audit", rep["ok"], text)
    if not getattr(a, "root", None):
        bs.save_state(cfg.root, last_audit={"at": bs.iso(bs.utcnow()), "ok": rep["ok"], "anchors": rep["anchors"],
                                            "mismatched": rep["mismatched_count"]})
    if not rep["ok"]:
        _alert("error", text)
    if not quiet:
        _out(rep, getattr(a, "json", False), text)
    return 0 if rep["ok"] else 2


def cmd_target_check(cfg, a):
    rep = bs.check_target(cfg, Path(a.to), prepare=a.prepare, label=a.label)
    lines = [f"hedef: {rep['target']}"]
    for c in rep["checks"]:
        mark = "TAMAM" if c["ok"] else ("HATA " if c["blocking"] else "UYARI")
        lines.append(f"  [{mark}] {c['check']}: {c['detail']}")
    if rep.get("disk"):
        lines.append(f"  disk kimliği: {rep['disk']['id']} ({rep['disk'].get('label')})")
    lines.append("SONUÇ: " + ("harici yedek için HAZIR" if rep["ok"] else "harici yedek için UYGUN DEĞİL"))
    _out(rep, a.json, "\n".join(lines))
    return 0 if rep["ok"] else 1


def cmd_status(cfg, a):
    st = bs.status(cfg)
    s = st["state"]
    lines = [f"yedek klasörü: {st['root']}",
             f"zincir: {s.get('chain') or '-'}, adım: {s.get('step', '-')}, son an: {s.get('last_ts_iso', '-')}",
             f"son tam: {(s.get('last_full') or {}).get('at', '-')}, son artımlı: {(s.get('last_incremental') or {}).get('at', '-')}",
             f"NAS: {(s.get('last_sync') or {}).get('at', '-')} ({'tamam' if (s.get('last_sync') or {}).get('ok') else 'yok/başarısız'}), "
             f"çevrimdışı: {(s.get('last_offline') or {}).get('at', '-')}, tatbikat: {(s.get('last_drill') or {}).get('at', '-')}"]
    if st.get("oplog"):
        lines.append(f"oplog penceresi: {st['oplog']['window_hours']} saat (en eski {st['oplog']['oldest_iso']})")
    lines += [f"UYARI: {w}" for w in st["warnings"]] or ["uyarı yok"]
    _out(st, a.json, "\n".join(lines))
    return 0


def cmd_restore(cfg, a):
    if not a.yes:
        print("Geri yükleme hedef veritabanını değiştirir. Emin iseniz --yes ekleyin.")
        return 1
    until = _parse_until(a.until, cfg)
    is_live = a.to_db == cfg.db_name
    if is_live and a.mode == "replace":
        port = int(os.environ.get("PORT", "8001") or 8001)
        with socket.socket() as s:
            s.settimeout(1)
            if s.connect_ex(("127.0.0.1", port)) == 0:
                print(f"Uygulama çalışıyor (port {port}). Canlı veritabanına geri yüklemeden önce uygulamayı durdurun.")
                return 1
        safety = bs.run_scheduled(cfg)  # the current state is backed up first
        print("güvenlik yedeği: " + _step_text(safety))
    with bs.RunLock(cfg.root):  # no backup run starts while the restore works
        staging, rep = bs.restore_to_staging(cfg, chain=a.chain, until=until)
        try:
            if not rep["ok"]:
                print("Geçici kopyada içerik özeti tutmadı; hedefe hiçbir şey yazılmadı.")
                _out(rep, True, "")
                return 1
            applied = bs.apply_to_target(cfg, staging.uri, a.to_uri, a.to_db, a.mode, "backup-cli",
                                         f"{rep['chain']} zinciri" + (f", {bs.iso(until)} anına" if until else "") + " geri yüklendi")
            rep["applied"] = applied
            if a.photos_to:
                staged = bs.Source(staging.uri, cfg.db_name)
                try:
                    paths = []
                    for d in staged.db.files.find({}, {"_id": 0, "storage_path": 1, "thumb_path": 1}):
                        paths += [p for p in (d.get("storage_path"), d.get("thumb_path")) if p]
                finally:
                    staged.close()
                rep["photos"] = bs.Vault(cfg.root).restore_to(Path(a.photos_to), paths)
        finally:
            staging.stop()
    ok = rep["ok"] and rep["applied"]["ok"] and not (rep.get("photos") or {}).get("bad_copies")
    text = (f"geri yükleme {rep['chain']}{' (' + bs.iso(until) + ' anına)' if until else ''}: geçici kopya doğrulandı, "
            f"hedefe aktarıldı ({a.mode}); hedef içerik özeti {'aynı' if rep['applied']['ok'] else 'FARKLI'}"
            + (f"; fotoğraf {rep['photos']['copied']} kopyalandı, {rep['photos']['bad_copies']} hatalı" if rep.get("photos") else ""))
    _log(cfg, "restore", ok, text)
    _out(rep, a.json, text)
    return 0 if ok else 1


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--env-file", help="ayrı ayar dosyası (yedek kullanıcısının bağlantısı vb.)")
    ap.add_argument("--json", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("run", "full", "incremental", "status"):
        sub.add_parser(name)
    au = sub.add_parser("audit")
    au.add_argument("--root", help="çapaları bir NAS/disk kopyasından oku")
    v = sub.add_parser("verify")
    v.add_argument("--root")
    v.add_argument("--deep-photos", action="store_true")
    d = sub.add_parser("drill")
    d.add_argument("--chain")
    s = sub.add_parser("sync")
    s.add_argument("--to")
    s.add_argument("--deep", action="store_true")
    o = sub.add_parser("offline")
    o.add_argument("--to", required=True)
    tc = sub.add_parser("target-check")
    tc.add_argument("--to", required=True)
    tc.add_argument("--prepare", action="store_true", help="klasörü ve disk kimlik dosyasını oluştur")
    tc.add_argument("--label", help="disk adı (ör. CCTV-YEDEK-1)")
    r = sub.add_parser("restore")
    r.add_argument("--chain")
    r.add_argument("--until")
    r.add_argument("--to-uri", required=True)
    r.add_argument("--to-db", required=True)
    r.add_argument("--mode", choices=["empty", "replace"], required=True)
    r.add_argument("--photos-to")
    r.add_argument("--yes", action="store_true")
    a = ap.parse_args(argv)
    load_dotenv(BACKEND / ".env")
    if a.env_file:
        load_dotenv(a.env_file, override=True)
    cfg = bs.Config.from_env()
    try:
        if a.cmd in ("run", "full", "incremental"):
            return cmd_backup(cfg, a, a.cmd)
        if a.cmd == "sync":
            return cmd_sync(cfg, a)
        if a.cmd == "offline":
            return cmd_sync(cfg, a, target=a.to, deep=True, label="offline")
        if a.cmd == "drill":
            return cmd_drill(cfg, a)
        if a.cmd == "verify":
            return cmd_verify(cfg, a)
        if a.cmd == "status":
            return cmd_status(cfg, a)
        if a.cmd == "audit":
            return cmd_audit(cfg, a)
        if a.cmd == "target-check":
            return cmd_target_check(cfg, a)
        if a.cmd == "restore":
            return cmd_restore(cfg, a)
    except Exception as e:  # BackupError, MongoDB unreachable, disk full, ...
        text = bs.mask_uri(f"{type(e).__name__}: {e}" if not isinstance(e, bs.BackupError) else str(e))
        _log(cfg, a.cmd, False, text)
        if a.cmd in ("run", "full", "incremental"):
            if a.cmd != "run":  # run_scheduled records its own failure
                bs.save_state(cfg.root, last_error={"at": bs.iso(bs.utcnow()), "message": text[:500]},
                              last_run={"kind": a.cmd, "ok": False, "at": bs.iso(bs.utcnow())})
            _alert("error", f"Yedekleme BAŞARISIZ ({a.cmd}): {text}")
        print(f"HATA: {text}")
        return 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
