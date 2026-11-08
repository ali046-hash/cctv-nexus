import { useEffect, useState } from "react";
import api from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Card, CardContent } from "@/components/ui/card";
import { Download, RotateCcw, DatabaseBackup, Loader2 } from "lucide-react";
import { toast } from "sonner";

const ZONES = ["Europe/Nicosia", "Europe/Istanbul", "Europe/London", "Europe/Berlin", "UTC"];
const KIND_LABEL = { daily: "Günlük", weekly: "Haftalık", monthly: "Aylık", manual: "Elle", "pre-restore": "Geri yükleme öncesi" };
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
    </div>
  );
}

export default function BackupPanel() {
  const [rows, setRows] = useState([]);
  const [busy, setBusy] = useState("");
  const load = () => api.get("/backups").then((r) => setRows(r.data));
  useEffect(() => { load(); }, []);

  const backupNow = async () => {
    setBusy("new");
    try { await api.post("/backups"); toast.success("Yedek alındı"); load(); }
    catch (e) { toast.error(e.response?.data?.detail || "Yedek alınamadı"); }
    finally { setBusy(""); }
  };
  const download = async (b) => {
    const r = await api.get(`/backups/${b.id}/download`, { responseType: "blob" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(r.data);
    a.download = `yedek_${b.created_at.slice(0, 16).replace(/:/g, "-")}.json.gz`;
    a.click();
  };
  const restore = async (b) => {
    if (!window.confirm(`${b.created_at.slice(0, 16).replace("T", " ")} yedeğine geri dönülsün mü?\nŞu anki veriler önce otomatik yedeklenir.`)) return;
    setBusy(b.id);
    try { await api.post(`/backups/${b.id}/restore`); toast.success("Geri yükleme tamamlandı"); load(); }
    catch (e) { toast.error(e.response?.data?.detail || "Geri yüklenemedi"); }
    finally { setBusy(""); }
  };

  return (
    <div className="space-y-4 pt-4" data-testid="backup-panel">
      <div className="flex items-end justify-between">
        <div>
          <div className="text-xs uppercase tracking-[0.18em] text-amber-600">Admin</div>
          <h2 className="text-2xl font-semibold">Yedekleme</h2>
          <p className="text-sm text-slate-500 mt-1">Her gün seçilen saatte otomatik yedek alınır (pazartesi haftalık, ayın 1&apos;i aylık olarak da işaretlenir). Yedekler silinmez.</p>
        </div>
        <Button onClick={backupNow} disabled={busy === "new"} className="bg-amber-500 text-slate-900 hover:bg-amber-400" data-testid="backup-now">
          {busy === "new" ? <Loader2 className="w-4 h-4 mr-2 animate-spin" /> : <DatabaseBackup className="w-4 h-4 mr-2" />} Şimdi Yedekle
        </Button>
      </div>
      <Card className="border-slate-200"><CardContent className="pt-6"><BackupSettingsForm /></CardContent></Card>
      <Card className="border-slate-200">
        <CardContent className="p-0 max-h-96 overflow-y-auto">
          <table className="w-full text-sm" data-testid="backup-table">
            <thead className="bg-slate-50 text-slate-600 text-xs uppercase sticky top-0">
              <tr>
                <th className="px-4 py-2 text-left">Tarih (bu bilgisayarın saati)</th><th className="px-4 py-2 text-left">Tür</th>
                <th className="px-4 py-2 text-left">Boyut</th><th className="px-4 py-2 text-left">Alan</th><th />
              </tr>
            </thead>
            <tbody>
              {rows.length === 0 && <tr><td colSpan={5} className="px-4 py-6 text-center text-slate-400">Henüz yedek yok</td></tr>}
              {rows.map((b) => (
                <tr key={b.id} className="border-t border-slate-100" data-testid="backup-row">
                  <td className="px-4 py-2 whitespace-nowrap">{new Date(b.created_at).toLocaleString("tr-TR")}</td>
                  <td className="px-4 py-2">{b.kinds.map((k) => KIND_LABEL[k] || k).join(" · ")}</td>
                  <td className="px-4 py-2 tabular-nums">{fmtSize(b.size)}</td>
                  <td className="px-4 py-2 uppercase text-xs">{b.created_by}</td>
                  <td className="px-4 py-2 text-right whitespace-nowrap">
                    <Button size="sm" variant="outline" onClick={() => download(b)} data-testid={`backup-download-${b.id}`}><Download className="w-3.5 h-3.5 mr-1" /> İndir</Button>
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
