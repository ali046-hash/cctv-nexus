import { useEffect, useRef, useState } from "react";
import api, { API } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Card, CardContent } from "@/components/ui/card";
import { Download, RotateCcw, DatabaseBackup, Loader2, Upload, AlertTriangle, HardDrive } from "lucide-react";
import { toast } from "sonner";

const ZONES = ["Europe/Nicosia", "Europe/Istanbul", "Europe/London", "Europe/Berlin", "UTC"];
const KIND_LABEL = {
  daily: "Günlük", weekly: "Haftalık", monthly: "Aylık", manual: "Elle",
  "pre-restore": "Geri yükleme öncesi", imported: "Dışarıdan yüklendi",
};
const fmtSize = (b) => (b > 1048576 ? `${(b / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(b / 1024))} KB`);

function BackupSettingsForm() {
  const [s, setS] = useState(null);
  useEffect(() => { api.get("/backups/settings").then((r) => setS(r.data)); }, []);
  if (!s) return null;
  const save = async () => {
    try {
      const r = await api.put("/backups/settings", { time: s.time, timezone: s.timezone, offset_hours: Number(s.offset_hours) });
      setS(r.data);
      toast.success("Yedekleme ayarları kaydedildi");
    } catch (e) {
      toast.error(e.response?.data?.detail || "Kaydedilemedi");
    }
  };
  return (
    <div className="grid grid-cols-1 md:grid-cols-5 gap-3 items-end">
      <div>
        <Label>Yedekleme Saati</Label>
        <Input type="time" value={s.time} onChange={(e) => setS({ ...s, time: e.target.value })} data-testid="backup-time" />
      </div>
      <div>
        <Label>Saat Dilimi (yaz/kış otomatik)</Label>
        <select className="h-9 w-full border border-slate-300 rounded-md px-2 text-sm bg-white" value={s.timezone}
          onChange={(e) => setS({ ...s, timezone: e.target.value })} data-testid="backup-timezone">
          {ZONES.map((z) => <option key={z} value={z}>{z}</option>)}
        </select>
      </div>
      <div>
        <Label>Elle Düzeltme (saat)</Label>
        <select className="h-9 w-full border border-slate-300 rounded-md px-2 text-sm bg-white" value={s.offset_hours}
          onChange={(e) => setS({ ...s, offset_hours: e.target.value })} data-testid="backup-offset">
          {[-2, -1, 0, 1, 2].map((o) => <option key={o} value={o}>{o > 0 ? `+${o}` : o}</option>)}
        </select>
      </div>
      <div className="text-xs text-slate-500 pb-2" data-testid="backup-local-now">Sistem saati: <b>{s.local_now}</b></div>
      <Button onClick={save} className="bg-slate-900 text-white hover:bg-slate-800" data-testid="backup-settings-save">Kaydet</Button>
      <MirrorStatus dir={s.mirror_dir} last={s.last_mirror} />
    </div>
  );
}

// Second copy on another disk: the only protection against losing this disk
function MirrorStatus({ dir, last }) {
  if (!dir) {
    return (
      <div className="md:col-span-5 flex items-start gap-2 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-800" data-testid="backup-mirror-status">
        <AlertTriangle className="w-4 h-4 shrink-0" />
        <span>
          Yedekler ve fotoğraflar şu an yalnızca bu sunucunun diskinde. Disk arızasına karşı <code>backend/.env</code> dosyasına
          {" "}<code>BACKUP_MIRROR_DIR</code> ile harici disk veya ağ klasörü tanımlayın; her yedekten sonra yeni fotoğraflar oraya da kopyalanır.
        </span>
      </div>
    );
  }
  const failed = last && !last.ok;
  return (
    <div className={`md:col-span-5 flex items-start gap-2 rounded-md border px-3 py-2 text-xs ${failed ? "border-rose-300 bg-rose-50 text-rose-800" : "border-emerald-300 bg-emerald-50 text-emerald-800"}`} data-testid="backup-mirror-status">
      {failed ? <AlertTriangle className="w-4 h-4 shrink-0" /> : <HardDrive className="w-4 h-4 shrink-0" />}
      <span>
        Yedek kopya klasörü: <b>{dir}</b>
        {last && (failed
          ? <> — son kopyalama başarısız ({new Date(last.at).toLocaleString("tr-TR")}): {last.error}</>
          : <> — son kopya {new Date(last.at).toLocaleString("tr-TR")}, {last.photos_copied} yeni fotoğraf kopyalandı</>)}
      </span>
    </div>
  );
}

// Weekly full + daily incremental backups, run by the server's scheduler (tools/backup_cli.py).
// Shown only once that system is in use; red when someone needs to act.
function ServerBackupStatus() {
  const [s, setS] = useState(null);
  useEffect(() => { api.get("/backups/server-status").then((r) => setS(r.data)).catch(() => setS(null)); }, []);
  if (!s || !s.configured) return null;
  const when = (r) => (r?.at ? new Date(r.at).toLocaleString("tr-TR") : "—");
  const bad = (s.problems || []).length > 0;
  return (
    <div className={`flex items-start gap-2 rounded-md border px-3 py-2 text-xs ${bad ? "border-rose-300 bg-rose-50 text-rose-800" : "border-emerald-300 bg-emerald-50 text-emerald-800"}`} data-testid="server-backup-status">
      {bad ? <AlertTriangle className="w-4 h-4 shrink-0" /> : <HardDrive className="w-4 h-4 shrink-0" />}
      <div className="space-y-0.5">
        <div>
          Sunucu yedekleri (haftalık tam + günlük artımlı): son tam <b>{when(s.last_full)}</b>, son artımlı <b>{when(s.last_incremental)}</b>,
          {" "}geri yükleme tatbikatı <b>{when(s.last_drill)}</b>{s.last_drill ? (s.last_drill.ok ? " (başarılı)" : " (BAŞARISIZ)") : ""}
        </div>
        {(s.problems || []).map((p) => <div key={p} className="font-semibold" data-testid="server-backup-problem">• {p}</div>)}
        {(s.notes || []).map((n) => <div key={n} className="text-amber-800">• {n}</div>)}
      </div>
    </div>
  );
}

export default function BackupPanel() {
  const [rows, setRows] = useState([]);
  const [busy, setBusy] = useState("");
  const fileRef = useRef(null);
  const [capacity, setCapacity] = useState(null);
  const load = () => api.get("/backups").then((r) => setRows(r.data));
  useEffect(() => {
    api.get("/system/capacity").then((r) => setCapacity(r.data)).catch(() => setCapacity(null));
  }, []);

  // Re-reads the stored backup: checksum, readability and record counts
  const verify = async (b) => {
    setBusy(b.id);
    try {
      const { data } = await api.get(`/backups/${b.id}/verify`);
      if (data.ok) {
        toast.success(data.sha256_recorded_now
          ? "Yedek okunabiliyor ve kayıt sayıları tutuyor. Bu yedeğin SHA-256 değeri bu kontrolde kaydedildi."
          : "Bütünlük tamam: SHA-256 eşleşti, yedek okunabiliyor, kayıt sayıları tutuyor.");
      } else {
        toast.error(data.missing
          ? "Yedek dosyası diskte bulunamadı."
          : `Yedekte sorun var: ${data.readable ? "" : "okunamıyor "}${data.checksum_ok === false ? "SHA-256 eşleşmiyor " : ""}${data.counts_match ? "" : "kayıt sayıları tutmuyor"}`.trim());
      }
    } catch (e) {
      toast.error(e.response?.data?.detail || "Doğrulama yapılamadı");
    } finally {
      setBusy("");
    }
  };

  // Adds a downloaded backup file to the list; restoring it is a separate, confirmed step
  const importFile = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setBusy("import");
    try {
      const fd = new FormData();
      fd.append("file", file);
      const { data } = await api.post("/backups/import", fd);
      const ph = data.imported_photos;
      toast.success(
        `Yedek dosyası listeye eklendi${ph ? ` (${ph.written} fotoğraf eklendi, ${ph.existing} zaten vardı)` : ""}. ` +
        "Verilere dönmek için satırdaki 'Geri Yükle'yi kullanın.",
        { duration: 8000 },
      );
      load();
    } catch (err) {
      toast.error(err.response?.data?.detail || "Yedek dosyası yüklenemedi");
    } finally {
      setBusy("");
    }
  };
  useEffect(() => { load(); }, []);

  const backupNow = async () => {
    setBusy("new");
    try { await api.post("/backups"); toast.success("Yedek alındı"); load(); }
    catch (e) { toast.error(e.response?.data?.detail || "Yedek alınamadı"); }
    finally { setBusy(""); }
  };
  // Full package (database + photos); can be large, so the browser downloads it directly
  const download = async (b) => {
    try {
      const { data } = await api.post(`/backups/${b.id}/package-ticket`);
      const a = document.createElement("a");
      a.href = `${API}/${data.path}`;
      a.rel = "noreferrer";
      a.click();
      toast.success("İndirme başladı (veritabanı + fotoğraflar)");
    } catch (e) {
      toast.error(e.response?.data?.detail || "İndirilemedi");
    }
  };
  const restore = async (b) => {
    if (!window.confirm(`${b.created_at.slice(0, 16).replace("T", " ")} yedeğine geri dönülsün mü?\nŞu anki veriler önce otomatik yedeklenir.`)) return;
    setBusy(b.id);
    try {
      const { data } = await api.post(`/backups/${b.id}/restore`);
      if (data.missing_photos) {
        toast.warning(`Geri yükleme tamamlandı, ancak ${data.missing_photos} fotoğraf dosyası bu sunucuda yok. Fotoğraflı yedek paketini (.zip) yükleyerek tamamlayabilirsiniz.`, { duration: 12000 });
      } else {
        toast.success("Geri yükleme tamamlandı");
      }
      load();
    }
    catch (e) { toast.error(e.response?.data?.detail || "Geri yüklenemedi"); }
    finally { setBusy(""); }
  };

  return (
    <div className="space-y-4 pt-4" data-testid="backup-panel">
      <div className="flex items-end justify-between">
        <div>
          <div className="text-xs uppercase tracking-[0.18em] text-amber-600">Admin</div>
          <h2 className="text-2xl font-semibold">Yedekleme</h2>
          <p className="text-sm text-slate-500 mt-1">Her gün seçilen saatte otomatik yedek alınır (pazartesi haftalık, ayın 1&apos;i aylık olarak da işaretlenir). Yedekler silinmez. &quot;İndir&quot; veritabanını ve tüm fotoğrafları tek bir .zip paketi olarak verir.</p>
        </div>
        <div className="flex gap-2">
          <input ref={fileRef} type="file" accept=".zip,.gz,application/zip,application/gzip" className="hidden" onChange={importFile} data-testid="backup-import-input" />
          <Button variant="outline" onClick={() => fileRef.current?.click()} disabled={busy === "import"} data-testid="backup-import">
            {busy === "import" ? <Loader2 className="w-4 h-4 mr-2 animate-spin" /> : <Upload className="w-4 h-4 mr-2" />} Yedek Dosyası Yükle
          </Button>
          <Button onClick={backupNow} disabled={busy === "new"} className="bg-amber-500 text-slate-900 hover:bg-amber-400" data-testid="backup-now">
            {busy === "new" ? <Loader2 className="w-4 h-4 mr-2 animate-spin" /> : <DatabaseBackup className="w-4 h-4 mr-2" />} Şimdi Yedekle
          </Button>
        </div>
      </div>
      {capacity && capacity.overall !== "ok" && (
        <div className={`flex items-start gap-2 rounded-md border px-3 py-2 text-xs ${capacity.overall === "info" ? "border-amber-300 bg-amber-50 text-amber-800" : "border-rose-300 bg-rose-50 text-rose-800"}`} data-testid="capacity-warning">
          <AlertTriangle className="w-4 h-4 shrink-0" />
          <span>
            Disk doluluk uyarısı ({capacity.overall === "critical" ? "kritik" : capacity.overall === "warn" ? "yüksek" : "bilgi"}):{" "}
            {capacity.disks.map((d) => `${d.name} %${d.used_pct} dolu, ${d.free_gb} GB boş`).join(" · ")}
          </span>
        </div>
      )}
      <ServerBackupStatus />
      <Card className="border-slate-200"><CardContent className="pt-6"><BackupSettingsForm /></CardContent></Card>
      <Card className="border-slate-200">
        <CardContent className="p-0 max-h-96 overflow-y-auto">
          <table className="w-full text-sm nx-head" data-testid="backup-table">
            <thead className="bg-slate-50 text-slate-600 text-xs uppercase sticky top-0">
              <tr>
                <th className="px-4 py-2 text-left">Tarih (bu bilgisayarın saati)</th><th className="px-4 py-2 text-left">Tür</th>
                <th className="px-4 py-2 text-left">Boyut</th><th className="px-4 py-2 text-left">Fotoğraf</th>
                <th className="px-4 py-2 text-left">Alan</th><th />
              </tr>
            </thead>
            <tbody>
              {rows.length === 0 && <tr><td colSpan={6} className="px-4 py-6 text-center text-slate-400">Henüz yedek yok</td></tr>}
              {rows.map((b) => (
                <tr key={b.id} className="border-t border-slate-100" data-testid="backup-row">
                  <td className="px-4 py-2 whitespace-nowrap">{new Date(b.created_at).toLocaleString("tr-TR")}</td>
                  <td className="px-4 py-2">{b.kinds.map((k) => KIND_LABEL[k] || k).join(" · ")}</td>
                  <td className="px-4 py-2 tabular-nums">{fmtSize(b.size)}</td>
                  <td className="px-4 py-2 tabular-nums whitespace-nowrap" data-testid="backup-photos">
                    {b.photos ? (
                      <>
                        {b.photos.count} <span className="text-slate-400">({fmtSize(b.photos.bytes || 0)})</span>
                        {b.photos.missing > 0 && <span className="ml-1 text-amber-600" title="Bu sunucuda dosyası bulunmayan fotoğraf kaydı">· {b.photos.missing} eksik</span>}
                      </>
                    ) : <span className="text-slate-400">—</span>}
                  </td>
                  <td className="px-4 py-2 uppercase text-xs">{b.created_by}</td>
                  <td className="px-4 py-2 text-right whitespace-nowrap">
                    <Button size="sm" variant="outline" onClick={() => verify(b)} disabled={!!busy} data-testid={`backup-verify-${b.id}`}>Doğrula</Button>
                    <Button size="sm" variant="outline" className="ml-2" onClick={() => download(b)} data-testid={`backup-download-${b.id}`}><Download className="w-3.5 h-3.5 mr-1" /> İndir</Button>
                    <Button size="sm" variant="outline" className="ml-2 text-rose-700" disabled={!!busy} onClick={() => restore(b)} data-testid={`backup-restore-${b.id}`}>
                      {busy === b.id ? <Loader2 className="w-3.5 h-3.5 mr-1 animate-spin" /> : <RotateCcw className="w-3.5 h-3.5 mr-1" />} Geri Yükle
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </CardContent>
      </Card>
    </div>
  );
}
