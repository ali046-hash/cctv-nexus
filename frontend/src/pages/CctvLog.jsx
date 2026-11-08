import { useCallback, useEffect, useMemo, useState } from "react";
import { useParams, useNavigate } from "react-router-dom";
import api from "@/lib/api";
import { useAuth } from "@/contexts/AuthContext";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import {
  Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
} from "@/components/ui/select";
import {
  Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { Search, X, Plus, Trash2, Eye, Building2, UserRound, ArrowLeft, Image as ImageIcon, Pencil } from "lucide-react";
import { toast } from "sonner";
import ImageUploader from "@/components/ImageUploader";

const todayStr = () => new Date().toISOString().slice(0, 10);
const nowStr = () => new Date().toTimeString().slice(0, 5);

const detectShift = (timeStr) => {
  const [h] = (timeStr || nowStr()).split(":").map(Number);
  if (h >= 6 && h < 14) return "Morning";
  if (h >= 14 && h < 22) return "Afternoon";
  return "Night";
};

const SHIFTS = ["Morning", "Afternoon", "Night"];
const PRIORITIES = ["Normal", "Important", "Urgent"];

const CATEGORY_META = {
  casino: { label: "Casino Log", icon: Eye, color: "text-emerald-700", pillBg: "bg-emerald-50 text-emerald-700" },
  hotel: { label: "Otel Günlüğü", icon: Building2, color: "text-slate-700", pillBg: "bg-slate-100 text-slate-700" },
  player: { label: "Oyuncu Bilgisi", icon: UserRound, color: "text-rose-700", pillBg: "bg-rose-50 text-rose-700" },
};

const EMPTY_FORM = () => ({
  date: todayStr(),
  time: nowStr(),
  shift: detectShift(nowStr()),
  location: "",
  priority: "Normal",
  message: "",
  images: [],
});

export default function CctvLog() {
  const { category: urlCategory } = useParams();
  const category = CATEGORY_META[urlCategory] ? urlCategory : "casino";
  const meta = CATEGORY_META[category];
  const Icon = meta.icon;
  const navigate = useNavigate();
  const { user } = useAuth();

  const [rows, setRows] = useState([]);
  const [query, setQuery] = useState("");
  const [fDate, setFDate] = useState("");
  const [fShift, setFShift] = useState("all");
  const [open, setOpen] = useState(false);
  const [editingId, setEditingId] = useState(null);
  const [form, setForm] = useState(EMPTY_FORM());
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    try {
      const r = await api.get("/logs", { params: { category } });
      setRows(r.data);
    } catch {
      setRows([]);
    }
  }, [category]);
  useEffect(() => { load(); }, [load]);

  const openCreate = () => {
    setEditingId(null);
    setForm(EMPTY_FORM());
    setOpen(true);
  };

  const openEdit = (r) => {
    setEditingId(r.id);
    setForm({
      date: r.date || todayStr(),
      time: r.time || nowStr(),
      shift: r.shift || detectShift(r.time),
      location: r.location || "",
      priority: r.priority || "Normal",
      message: r.message || "",
      images: r.images || [],
    });
    setOpen(true);
  };

  const submit = async (e) => {
    e?.preventDefault?.();
    if (!form.message.trim()) {
      toast.error("Lütfen bir mesaj girin");
      return;
    }
    setSaving(true);
    try {
      const payload = { ...form, category };
      if (editingId) {
        await api.put(`/logs/${editingId}`, payload);
        toast.success("Güncellendi");
      } else {
        await api.post("/logs", payload);
        toast.success("Kayıt eklendi");
      }
      setOpen(false);
      load();
    } catch (err) {
      toast.error(err.response?.data?.detail || "Kaydedilemedi");
    } finally {
      setSaving(false);
    }
  };

  const del = async (id, e) => {
    e?.stopPropagation?.();
    if (!window.confirm("Bu kaydı silmek istediğinize emin misiniz?")) return;
    try {
      await api.delete(`/logs/${id}`);
      toast.success("Silindi");
      load();
    } catch (err) {
      toast.error(err.response?.data?.detail || "Silinemedi");
    }
  };

  const filtered = useMemo(() => {
    const base = rows.filter((r) => (!fDate || r.date === fDate) && (fShift === "all" || r.shift === fShift));
    if (!query.trim()) return base;
    const q = query.toLowerCase();
    return base.filter((r) =>
      [r.message, r.location, r.created_by, r.date]
        .filter(Boolean)
        .some((v) => String(v).toLowerCase().includes(q))
    );
  }, [rows, query, fDate, fShift]);

  return (
    <div className="space-y-5">
      <button
        type="button"
        onClick={() => navigate("/cctv-log")}
        className="text-xs text-slate-500 hover:text-slate-900 flex items-center gap-1"
        data-testid="cctv-back-dashboard"
      >
        <ArrowLeft className="w-3.5 h-3.5" /> CCTV Log Panosu
      </button>

      <div className="flex items-end justify-between gap-4 flex-wrap">
        <div>
          <div className="text-xs uppercase tracking-[0.18em] text-amber-600">Surveillance</div>
          <h1 className={`text-3xl font-semibold flex items-center gap-2 ${meta.color}`}>
            <Icon className="w-7 h-7" /> {meta.label}
          </h1>
          <div className="text-xs text-slate-500 mt-1">
            Showing <b>{filtered.length}</b> of <b>{rows.length}</b> items.
          </div>
        </div>
        <Button
          data-testid="create-log-btn"
          onClick={openCreate}
          className="bg-emerald-600 hover:bg-emerald-700 text-white"
        >
          <Plus className="w-4 h-4 mr-2" /> Create Log
        </Button>
      </div>

      <div className="flex justify-center" data-testid="log-searchbar">
        <div className="w-full max-w-3xl flex items-center gap-2 bg-white border border-slate-300 rounded-full shadow-sm px-4 py-1.5 focus-within:ring-2 focus-within:ring-amber-400">
          <Search className="w-4 h-4 text-slate-400 shrink-0" />
          <input data-testid="log-search" value={query} onChange={(e) => setQuery(e.target.value)}
            placeholder="Ara: user, date, info…" className="flex-1 min-w-0 bg-transparent outline-none text-sm h-8" />
          <div className="h-6 w-px bg-slate-200" />
          <input data-testid="log-filter-date" type="date" value={fDate} onChange={(e) => setFDate(e.target.value)}
            className="bg-transparent outline-none text-xs text-slate-600 h-8" />
          <div className="h-6 w-px bg-slate-200" />
          <select data-testid="log-filter-shift" value={fShift} onChange={(e) => setFShift(e.target.value)}
            className="bg-transparent outline-none text-xs text-slate-600 h-8">
            <option value="all">Tüm Vardiyalar</option>
            {SHIFTS.map((x) => <option key={x} value={x}>{x}</option>)}
          </select>
          {(query || fDate || fShift !== "all") && (
            <button type="button" data-testid="log-filter-clear" title="Temizle"
              onClick={() => { setQuery(""); setFDate(""); setFShift("all"); }} className="text-slate-400 hover:text-slate-900">
              <X className="w-4 h-4" />
            </button>
          )}
        </div>
      </div>

      {/* Simple table */}
      <div className="border border-slate-200 rounded overflow-hidden bg-white">
        <table className="w-full text-sm">
          <thead className="bg-slate-50 text-slate-600 text-xs uppercase tracking-wider">
            <tr>
              <th className="px-3 py-2 text-left w-40">kullanıcı (User)</th>
              <th className="px-3 py-2 text-left w-28">Date</th>
              <th className="px-3 py-2 text-left w-20">time</th>
              <th className="px-3 py-2 text-left w-28">shift</th>
              <th className="px-3 py-2 text-left">info</th>
              <th className="px-3 py-2 text-center w-14">pic</th>
              <th className="px-3 py-2 text-right w-24"></th>
            </tr>

          </thead>
          <tbody>
            {filtered.length === 0 && (
              <tr>
                <td colSpan={7} className="py-10 text-center text-slate-400">
                  Henüz kayıt yok. Yukarıdan <b>Create Log</b> ile ekleyin.
                </td>
              </tr>
            )}
            {filtered.map((r) => {
              const canEdit = r.created_by === user?.username || user?.role === "admin";
              return (
                <tr
                  key={r.id}
                  data-testid="log-row"
                  onClick={() => canEdit && openEdit(r)}
                  className={`border-t border-slate-100 hover:bg-amber-50/40 ${canEdit ? "cursor-pointer" : ""}`}
                >
                  <td className="px-3 py-2 font-medium uppercase text-slate-800">{r.created_by}</td>
                  <td className="px-3 py-2 text-slate-600">{r.date}</td>
                  <td className="px-3 py-2 text-slate-600 tabular-nums">{r.time}</td>
                  <td className="px-3 py-2">
                    {r.shift && (
                      <span className={`inline-block text-[11px] px-2 py-0.5 rounded ${meta.pillBg}`}>{r.shift}</span>
                    )}
                  </td>
                  <td className="px-3 py-2 text-slate-800"><div className="max-w-[520px] break-words whitespace-pre-wrap">{r.message}</div></td>
                  <td className="px-3 py-2 text-center">
                    {r.images?.length > 0 && (
                      <span className="inline-flex items-center gap-1 text-slate-500" title={`${r.images.length} photo(s)`}>
                        <ImageIcon className="w-4 h-4" />
                        <span className="text-xs">{r.images.length}</span>
                      </span>
                    )}
                  </td>
                  <td className="px-3 py-2 text-right">
                    {canEdit && (
                      <div className="flex items-center justify-end gap-2">
                        <button
                          type="button"
                          onClick={(e) => { e.stopPropagation(); openEdit(r); }}
                          className="text-slate-400 hover:text-slate-900"
                          title="Düzenle"
                          data-testid={`log-edit-${r.id}`}
                        >
                          <Pencil className="w-4 h-4" />
                        </button>
                        <button
                          type="button"
                          onClick={(e) => del(r.id, e)}
                          className="text-slate-400 hover:text-red-600"
                          title="Sil"
                          data-testid={`log-delete-${r.id}`}
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </div>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {/* === Dialog form === */}
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-w-3xl">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <Icon className={`w-5 h-5 ${meta.color}`} />
              {editingId ? "Edit Log" : "New Log"} · {meta.label}
            </DialogTitle>
          </DialogHeader>
          <form onSubmit={submit} className="space-y-4">
            <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
              <div>
                <Label>Date</Label>
                <Input type="date" value={form.date} onChange={(e) => setForm({ ...form, date: e.target.value })} />
              </div>
              <div>
                <Label>Time</Label>
                <Input type="time" value={form.time} onChange={(e) => setForm({ ...form, time: e.target.value, shift: detectShift(e.target.value) })} />
              </div>
              <div>
                <Label>Shift</Label>
                <Select value={form.shift} onValueChange={(v) => setForm({ ...form, shift: v })}>
                  <SelectTrigger><SelectValue /></SelectTrigger>
                  <SelectContent>{SHIFTS.map((s) => <SelectItem key={s} value={s}>{s}</SelectItem>)}</SelectContent>
                </Select>
              </div>
              <div>
                <Label>Priority</Label>
                <Select value={form.priority} onValueChange={(v) => setForm({ ...form, priority: v })}>
                  <SelectTrigger><SelectValue /></SelectTrigger>
                  <SelectContent>{PRIORITIES.map((p) => <SelectItem key={p} value={p}>{p}</SelectItem>)}</SelectContent>
                </Select>
              </div>
            </div>
            <div>
              <Label>Location (optional)</Label>
              <Input placeholder="örn. AR-3, Cage, Lobi" value={form.location} onChange={(e) => setForm({ ...form, location: e.target.value })} />
            </div>
            <div>
              <Label>Message / Info</Label>
              <Textarea
                data-testid="log-message-input"
                rows={5}
                className="font-mono text-sm max-w-[72ch] break-words"
                maxLength={5000}
                wrap="soft"
                placeholder="Olayı veya durumu yazın…"
                value={form.message}
                onChange={(e) => setForm({ ...form, message: e.target.value })}
              />
              <div className="text-[11px] text-slate-500 mt-1">{form.message.length}/5000 karakter · satır genişliği ~72 harf</div>
            </div>
            <ImageUploader
              value={form.images}
              onChange={(ids) => setForm({ ...form, images: ids })}
              label="Photos"
            />
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setOpen(false)}>Vazgeç</Button>
              <Button type="submit" disabled={saving} data-testid="log-save-btn" className="bg-slate-900 text-white hover:bg-slate-800">
                {saving ? "Kaydediliyor…" : (editingId ? "Güncelle" : "Kaydet")}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}
