import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ArrowLeft, Lock, NotebookPen, Pencil, Pin, PinOff, Plus, Trash2 } from "lucide-react";
import { toast } from "sonner";
import api from "@/lib/api";
import PageHeader from "@/components/PageHeader";
import ReportActions from "@/components/ReportActions";
import { DateRange, SearchBox, filterParams, highlight, useDebounced } from "@/components/ListFilters";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";

export const IMPORTANCE = {
  low: { label: "Düşük", badge: "nx-badge-neutral", bar: "bg-slate-400" },
  normal: { label: "Normal", badge: "nx-badge-info", bar: "bg-sky-500" },
  high: { label: "Yüksek", badge: "nx-badge-warning", bar: "bg-amber-500" },
  critical: { label: "Kritik", badge: "nx-badge-danger", bar: "bg-red-500" },
};
const today = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};
const now = () => new Date().toTimeString().slice(0, 5);
const EMPTY = () => ({ title: "", body: "", importance: "normal", pinned: false, note_date: today(), note_time: now() });

// CCTV Log · Kendime Not: notes only their author can see (the server enforces it)
export default function Notes() {
  const navigate = useNavigate();
  const [rows, setRows] = useState([]);
  const [total, setTotal] = useState(0);
  const [q, setQ] = useState("");
  const [range, setRange] = useState({ from: "", to: "" });
  const [importance, setImportance] = useState("");
  const [onlyPinned, setOnlyPinned] = useState(false);
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState(null);
  const [form, setForm] = useState(EMPTY());
  const [saving, setSaving] = useState(false);
  const dq = useDebounced(q);

  const load = useCallback(async () => {
    const p = filterParams({ q: dq, from: range.from, to: range.to, importance });
    if (onlyPinned) p.set("pinned", "true");
    try {
      const r = await api.get(`/notes?${p.toString()}`);
      setRows(r.data);
      setTotal(Number(r.headers["x-total-count"] || 0));
    } catch {
      setRows([]);
      setTotal(0);
    }
  }, [dq, range.from, range.to, importance, onlyPinned]);
  useEffect(() => { load(); }, [load]);

  const openNew = () => { setEditing(null); setForm(EMPTY()); setOpen(true); };
  const openEdit = (n) => {
    setEditing(n.id);
    setForm({ title: n.title, body: n.body || "", importance: n.importance, pinned: n.pinned, note_date: n.note_date || today(), note_time: n.note_time || "" });
    setOpen(true);
  };
  const save = async (e) => {
    e?.preventDefault?.();
    if (!form.title.trim()) return toast.error("Başlık girin");
    setSaving(true);
    try {
      if (editing) await api.put(`/notes/${editing}`, form);
      else await api.post("/notes", form);
      toast.success(editing ? "Not güncellendi" : "Not eklendi");
      setOpen(false);
      load();
    } catch (err) {
      const d = err.response?.data?.detail;
      toast.error(Array.isArray(d) ? d[0]?.msg || "Kaydedilemedi" : d || "Kaydedilemedi");
    } finally {
      setSaving(false);
    }
  };
  const togglePin = async (n, e) => {
    e.stopPropagation();
    await api.patch(`/notes/${n.id}`, { pinned: !n.pinned });
    load();
  };
  const del = async (n, e) => {
    e.stopPropagation();
    if (!window.confirm(`“${n.title}” notu silinsin mi?`)) return;
    await api.delete(`/notes/${n.id}`);
    toast.success("Not silindi");
    load();
  };

  return (
    <div className="space-y-6">
      <button type="button" onClick={() => navigate("/cctv-log")} className="text-[0.8rem] text-slate-500 hover:text-slate-900 flex items-center gap-1" data-testid="notes-back">
        <ArrowLeft className="w-3.5 h-3.5" /> CCTV Log
      </button>
      <PageHeader
        icon={NotebookPen}
        eyebrow="CCTV Log · Kendime Not"
        title="Notlarım"
        description={<span className="inline-flex items-center gap-1.5"><Lock className="w-3.5 h-3.5 text-amber-600" /> Bu notları yalnızca siz görürsünüz. Toplam {total} not.</span>}
        filters={<>
          <SearchBox value={q} onChange={setQ} placeholder="Notlarda ara…" testId="notes-search" />
          <DateRange from={range.from} to={range.to} onChange={setRange} testId="notes-dates" />
        </>}
        actions={<>
          <ReportActions kind="notes" title="Kendime Notlar" filters={{ q: dq, ...range }} />
          <Button onClick={openNew} className="bg-slate-900 text-white hover:bg-slate-800" data-testid="note-new">
            <Plus className="w-4 h-4 mr-2" /> Yeni not
          </Button>
        </>}
      />

      <div className="flex items-center gap-2 flex-wrap" data-testid="notes-filters">
        {[["", "Tümü"], ["critical", "Kritik"], ["high", "Yüksek"], ["normal", "Normal"], ["low", "Düşük"]].map(([v, label]) => (
          <button key={v || "all"} type="button" onClick={() => setImportance(v)} data-testid={`notes-importance-${v || "all"}`}
                  className={`h-8 px-3 rounded-full text-[0.78rem] font-semibold border transition ${importance === v ? "border-amber-500 bg-amber-500/15 text-amber-700" : "border-slate-200 bg-white text-slate-600 hover:border-slate-300"}`}>
            {label}
          </button>
        ))}
        <span className="w-px h-5 bg-slate-200 mx-1" />
        <button type="button" onClick={() => setOnlyPinned((v) => !v)} data-testid="notes-only-pinned"
                className={`h-8 px-3 rounded-full text-[0.78rem] font-semibold border inline-flex items-center gap-1.5 transition ${onlyPinned ? "border-amber-500 bg-amber-500/15 text-amber-700" : "border-slate-200 bg-white text-slate-600 hover:border-slate-300"}`}>
          <Pin className="w-3.5 h-3.5" /> Sabitlenenler
        </button>
      </div>

      {rows.length === 0 ? (
        <div className="nx-card py-16 text-center text-slate-500" data-testid="notes-empty">
          {dq || range.from || range.to || importance || onlyPinned ? "Bu filtrelerle not bulunamadı." : "Henüz notunuz yok. “Yeni not” ile ekleyin."}
        </div>
      ) : (
        <div className="grid grid-cols-3 gap-4" data-testid="notes-grid">
          {rows.map((n) => {
            const imp = IMPORTANCE[n.importance] || IMPORTANCE.normal;
            return (
              <article key={n.id} onClick={() => openEdit(n)} data-testid="note-card"
                       className={`nx-card relative overflow-hidden p-5 cursor-pointer transition hover:-translate-y-0.5 hover:!border-amber-500/50 ${n.pinned ? "!border-amber-500/60" : ""}`}>
                <span className={`absolute left-0 top-0 bottom-0 w-1 ${imp.bar}`} aria-hidden />
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className={`nx-badge ${imp.badge}`}>{imp.label}</span>
                      {n.pinned && <span className="nx-badge nx-badge-gold plain"><Pin className="w-3 h-3" /> Sabit</span>}
                    </div>
                    <h3 className="mt-2 text-[1.02rem] font-bold text-slate-900 leading-snug break-words">{highlight(n.title, dq)}</h3>
                  </div>
                  <div className="flex items-center gap-1 shrink-0">
                    <button type="button" onClick={(e) => togglePin(n, e)} className="p-1.5 rounded-md text-slate-400 hover:text-amber-600 hover:bg-amber-500/10"
                            title={n.pinned ? "Sabitlemeyi kaldır" : "Sabitle"} aria-label={n.pinned ? "Sabitlemeyi kaldır" : "Sabitle"} data-testid="note-pin">
                      {n.pinned ? <PinOff className="w-4 h-4" /> : <Pin className="w-4 h-4" />}
                    </button>
                    <button type="button" onClick={(e) => { e.stopPropagation(); openEdit(n); }} className="p-1.5 rounded-md text-slate-400 hover:text-slate-900 hover:bg-slate-100" aria-label="Düzenle">
                      <Pencil className="w-4 h-4" />
                    </button>
                    <button type="button" onClick={(e) => del(n, e)} className="p-1.5 rounded-md text-slate-400 hover:text-red-600 hover:bg-red-50" aria-label="Sil" data-testid="note-delete">
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </div>
                </div>
                {n.body && <p className="mt-2 text-[0.84rem] text-slate-600 whitespace-pre-wrap break-words line-clamp-5">{highlight(n.body, dq)}</p>}
                <div className="mt-4 pt-3 border-t border-slate-100 text-[0.74rem] text-slate-500 nx-num">
                  {n.note_date}{n.note_time ? ` · ${n.note_time}` : ""}
                </div>
              </article>
            );
          })}
        </div>
      )}

      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-w-2xl" data-testid="note-dialog">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2"><NotebookPen className="w-5 h-5 text-amber-600" /> {editing ? "Notu düzenle" : "Yeni not"}</DialogTitle>
          </DialogHeader>
          <form onSubmit={save} className="space-y-4">
            <div>
              <Label htmlFor="note-title">Başlık</Label>
              <Input id="note-title" data-testid="note-title" value={form.title} maxLength={200} autoFocus
                     onChange={(e) => setForm({ ...form, title: e.target.value })} placeholder="Kısa bir başlık" />
            </div>
            <div>
              <Label htmlFor="note-body">Açıklama</Label>
              <Textarea id="note-body" data-testid="note-body" rows={7} maxLength={20000} value={form.body}
                        onChange={(e) => setForm({ ...form, body: e.target.value })} placeholder="Notunuz…" />
            </div>
            <div className="grid grid-cols-3 gap-3">
              <div>
                <Label htmlFor="note-date">Tarih</Label>
                <Input id="note-date" type="date" value={form.note_date} onChange={(e) => setForm({ ...form, note_date: e.target.value })} />
              </div>
              <div>
                <Label htmlFor="note-time">Saat</Label>
                <Input id="note-time" type="time" value={form.note_time} onChange={(e) => setForm({ ...form, note_time: e.target.value })} />
              </div>
              <div>
                <Label>Önem derecesi</Label>
                <div className="grid grid-cols-4 gap-1 mt-1" role="radiogroup" aria-label="Önem derecesi">
                  {Object.entries(IMPORTANCE).map(([k, v]) => (
                    <button key={k} type="button" role="radio" aria-checked={form.importance === k} onClick={() => setForm({ ...form, importance: k })}
                            data-testid={`note-importance-${k}`} title={v.label}
                            className={`h-10 rounded-lg text-[0.72rem] font-semibold border transition ${form.importance === k ? "border-amber-500 bg-amber-500/15 text-slate-900" : "border-slate-200 text-slate-500 hover:border-slate-300"}`}>
                      {v.label}
                    </button>
                  ))}
                </div>
              </div>
            </div>
            <label className="flex items-center gap-2 text-[0.86rem] text-slate-700 cursor-pointer select-none">
              <input type="checkbox" checked={form.pinned} onChange={(e) => setForm({ ...form, pinned: e.target.checked })} className="w-4 h-4 accent-amber-500" data-testid="note-pinned" />
              Önemli notları en üstte tut (sabitle)
            </label>
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setOpen(false)}>Vazgeç</Button>
              <Button type="submit" disabled={saving} className="bg-slate-900 text-white hover:bg-slate-800" data-testid="note-save">
                {saving ? "Kaydediliyor…" : editing ? "Güncelle" : "Kaydet"}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}
