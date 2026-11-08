import { useEffect, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useAutosave } from "@/lib/autosave";
import api from "@/lib/api";
import { useLookups } from "@/lib/lookups";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Card, CardContent } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Save, ArrowLeft, FileDown, Mail, ImagePlus, X, Loader2 } from "lucide-react";
import { toast } from "sonner";
import SendEmailDialog from "@/components/SendEmailDialog";
import { API } from "@/lib/api";
import { authedUrl } from "@/components/ImageUploader";

const todayStr = () => new Date().toISOString().slice(0, 10);

const EMPTY = {
  location: "",
  date: todayStr(),
  subject: "",
  karar: "",
  talep_eden: "",
  guests: [
    { name: "", guest_id: "" },
    { name: "", guest_id: "" },
    { name: "", guest_id: "" },
  ],
  explanation: "",
  images: ["", "", ""],
  hazirlayan: "",
};

export default function BlacklistForm() {
  const { id } = useParams();
  const navigate = useNavigate();
  const isNew = !id || id === "new";
  const lookupsData = useLookups();
  const lookups = lookupsData || {
    blacklist_locations: [], blacklist_subjects: [], blacklist_karar: [], team_members: [],
  };
  const [form, setForm] = useState(EMPTY);
  const [report, setReport] = useState(null);
  const [saving, setSaving] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [mailOpen, setMailOpen] = useState(false);

  useEffect(() => {
    if (isNew) return;
    api.get(`/blacklist/${id}`).then((r) => {
      setReport(r.data);
      const guests = r.data.guests || [];
      while (guests.length < 3) guests.push({ name: "", guest_id: "" });
      const imgs = [...(r.data.images || [])];
      while (imgs.length < 3) imgs.push("");
      setForm({
        location: r.data.location || "",
        date: r.data.date || todayStr(),
        subject: r.data.subject || "",
        karar: r.data.karar || "",
        talep_eden: r.data.talep_eden || "",
        guests: guests.slice(0, 3),
        explanation: r.data.explanation || "",
        images: imgs.slice(0, 3),
        hazirlayan: r.data.hazirlayan || "",
      });
    });
  }, [id, isNew]);

  const update = (k, v) => setForm((f) => ({ ...f, [k]: v }));
  const updateGuest = (idx, k, v) =>
    setForm((f) => ({
      ...f,
      guests: f.guests.map((g, i) => (i === idx ? { ...g, [k]: v } : g)),
    }));

  const save = async ({ auto = false } = {}) => {
    if (!form.subject) {
      if (!auto) toast.error("Subject seçin");
      return;
    }
    setSaving(true);
    try {
      // Keep only non-empty slot IDs when saving (backend stores a flat list)
      const payload = { ...form, images: (form.images || []).filter(Boolean) };
      if (isNew) {
        const r = await api.post("/blacklist", payload);
        toast.success(auto ? "Otomatik kaydedildi" : "Kaydedildi");
        navigate(`/blacklist/${r.data.id}`, { replace: true });
      } else {
        await api.put(`/blacklist/${id}`, payload);
        toast.success(auto ? "Otomatik kaydedildi" : "Güncellendi");
      }
    } catch (e) {
      toast.error(e.response?.data?.detail || "Kaydedilemedi");
    } finally {
      setSaving(false);
    }
  };

  const downloadPdf = async () => {
    if (isNew || !report?.id) {
      toast.error("Önce kaydedin");
      return;
    }
    setDownloading(true);
    try {
      await api.put(`/blacklist/${report.id}`, { ...form, images: (form.images || []).filter(Boolean) });
      const r = await api.get(`/blacklist/${report.id}/pdf`, { responseType: "blob" });
      const url = URL.createObjectURL(r.data);
      const a = document.createElement("a");
      a.href = url;
      a.download = `blacklist_${String(report.details_no).padStart(2, "0")}.pdf`;
      a.click();
      URL.revokeObjectURL(url);
      toast.success("PDF indirildi");
    } catch (e) {
      toast.error("İndirme başarısız");
    } finally {
      setDownloading(false);
    }
  };

  const autosaveRef = useAutosave(save);

  return (
    <div className="space-y-4" ref={autosaveRef}>
      <div className="flex items-center justify-between flex-wrap gap-2">
        <button onClick={() => navigate("/blacklist")} className="text-xs text-slate-500 hover:text-slate-900 flex items-center gap-1" data-testid="back-blacklist">
          <ArrowLeft className="w-3.5 h-3.5" /> Blacklist
        </button>
        <div className="flex items-center gap-2">
          {!isNew && report?.id && (
            <>
              <Button
                onClick={downloadPdf}
                disabled={downloading}
                variant="outline"
                data-testid="bl-pdf"
              >
                <FileDown className="w-4 h-4 mr-2" /> {downloading ? "İndiriliyor…" : "PDF İndir"}
              </Button>
              <Button
                onClick={() => setMailOpen(true)}
                variant="outline"
                data-testid="bl-mail"
              >
                <Mail className="w-4 h-4 mr-2" /> Mail Gönder
              </Button>
            </>
          )}
          <Button onClick={save} disabled={saving} data-testid="save-blacklist" className="bg-slate-900 text-white hover:bg-slate-800">
            <Save className="w-4 h-4 mr-2" /> {saving ? "Kaydediliyor…" : "Kaydet"}
          </Button>
        </div>
      </div>

      {/* === Excel-style form === */}
      <Card className="border-2 border-slate-900 bg-white max-w-5xl mx-auto">
        <CardContent className="p-6 space-y-4">
          {/* Title (merged C10:M11) */}
          <div className="text-center bg-slate-900 text-amber-50 py-3 rounded">
            <h2 className="text-xl font-bold tracking-wider">BLACKLİST TALEP FORMU</h2>
          </div>

          {/* Top row: 3 photo slots + Details number */}
          <div className="grid grid-cols-[1fr_1fr_1fr_auto] gap-3 items-center">
            {[0, 1, 2].map((i) => (
              <PhotoSlot
                key={i}
                value={form.images[i] || ""}
                onChange={(v) =>
                  setForm((f) => {
                    const imgs = [...(f.images || ["", "", ""])];
                    while (imgs.length < 3) imgs.push("");
                    imgs[i] = v;
                    return { ...f, images: imgs };
                  })
                }
                testid={`bl-photo-${i}`}
              />
            ))}
            <div className="flex flex-col items-end justify-center gap-1">
              <div className="bg-slate-100 px-4 py-1 border border-slate-400 text-xs uppercase font-semibold tracking-wider">
                Details
              </div>
              <div className="bg-amber-50 border-2 border-slate-900 px-6 py-1 font-mono font-bold text-lg min-w-[80px] text-center">
                {report?.details_no ? String(report.details_no).padStart(2, "0") : "NEW"}
              </div>
            </div>
          </div>

          {/* Two-column grid matching Excel layout */}
          <div className="grid grid-cols-2 gap-6">
            {/* LEFT column */}
            <div className="space-y-2">
              <FormRow label="Location">
                <Select value={form.location} onValueChange={(v) => update("location", v)}>
                  <SelectTrigger data-testid="bl-location"><SelectValue placeholder="—" /></SelectTrigger>
                  <SelectContent>
                    {lookups.blacklist_locations.map((v) => <SelectItem key={v} value={v}>{v}</SelectItem>)}
                  </SelectContent>
                </Select>
              </FormRow>
              <FormRow label="Date">
                <Input type="date" value={form.date} onChange={(e) => update("date", e.target.value)} data-testid="bl-date" />
              </FormRow>
              <FormRow label="Subject">
                <Select value={form.subject} onValueChange={(v) => update("subject", v)}>
                  <SelectTrigger data-testid="bl-subject"><SelectValue placeholder="—" /></SelectTrigger>
                  <SelectContent>
                    {lookups.blacklist_subjects.map((v) => <SelectItem key={v} value={v}>{v}</SelectItem>)}
                  </SelectContent>
                </Select>
              </FormRow>
              <FormRow label="Karar">
                <Select value={form.karar} onValueChange={(v) => update("karar", v)}>
                  <SelectTrigger data-testid="bl-karar"><SelectValue placeholder="—" /></SelectTrigger>
                  <SelectContent>
                    {lookups.blacklist_karar.map((v) => <SelectItem key={v} value={v}>{v}</SelectItem>)}
                  </SelectContent>
                </Select>
              </FormRow>
            </div>

            {/* RIGHT column */}
            <div className="space-y-2">
              <FormRow label="Talep Eden">
                <Select value={form.talep_eden} onValueChange={(v) => update("talep_eden", v)}>
                  <SelectTrigger data-testid="bl-talep-eden"><SelectValue placeholder="—" /></SelectTrigger>
                  <SelectContent>
                    {(lookups.blacklist_talep_eden || lookups.team_members).map((v) => <SelectItem key={v} value={v}>{v}</SelectItem>)}
                  </SelectContent>
                </Select>
              </FormRow>
              {[0, 1, 2].map((i) => (
                <div key={i} className="space-y-2">
                  <FormRow label="Guest Name">
                    <Input
                      value={form.guests[i]?.name || ""}
                      onChange={(e) => updateGuest(i, "name", e.target.value)}
                      data-testid={`bl-guest-name-${i}`}
                      placeholder="Guest Name"
                    />
                  </FormRow>
                  <FormRow label="Guest Id">
                    <Input
                      value={form.guests[i]?.guest_id || ""}
                      onChange={(e) => updateGuest(i, "guest_id", e.target.value)}
                      data-testid={`bl-guest-id-${i}`}
                      placeholder="Guest Id"
                    />
                  </FormRow>
                </div>
              ))}
            </div>
          </div>

          {/* EXPLANATION (F24 label + C27:M27 textarea) */}
          <div className="pt-4">
            <div className="text-center bg-slate-100 py-2 border-2 border-slate-900 text-sm font-bold uppercase tracking-wider mb-0">
              EXPLANATION
            </div>
            <Textarea
              value={form.explanation}
              onChange={(e) => update("explanation", e.target.value)}
              rows={10}
              className="border-2 border-slate-900 rounded-none border-t-0 text-sm leading-relaxed"
              placeholder="Açıklama…"
              data-testid="bl-explanation"
            />
          </div>

          {/* Photos removed from bottom — top 3 slots handle attachments now */}

          {/* Hazırlayan — centered at bottom */}
          <div className="pt-6 flex justify-center">
            <div className="flex items-center gap-3 border-t-2 border-slate-900 pt-4 min-w-[280px]">
              <span className="text-xs uppercase tracking-wider font-semibold text-slate-700">Hazırlayan:</span>
              <Select value={form.hazirlayan} onValueChange={(v) => update("hazirlayan", v)}>
                <SelectTrigger className="w-56 bg-amber-50 border-slate-400 font-semibold" data-testid="bl-hazirlayan">
                  <SelectValue placeholder="— seçin —" />
                </SelectTrigger>
                <SelectContent>
                  {lookups.team_members.map((v) => <SelectItem key={v} value={v}>{v}</SelectItem>)}
                </SelectContent>
              </Select>
            </div>
          </div>
        </CardContent>
      </Card>

      {!isNew && report?.id && (
        <SendEmailDialog
          open={mailOpen}
          onOpenChange={setMailOpen}
          kind="blacklist"
          recordId={report.id}
          defaultSubject={`Blacklist Talep Formu #${String(report.details_no).padStart(2, "0")} — ${report.subject || ""}`}
        />
      )}
    </div>
  );
}

function FormRow({ label, children }) {
  return (
    <div className="grid grid-cols-[130px_1fr] items-center gap-0 border border-slate-400">
      <div className="bg-slate-100 px-3 py-2 text-xs uppercase font-semibold tracking-wide whitespace-nowrap border-r border-slate-400">
        {label}
      </div>
      <div className="px-2 py-1">{children}</div>
    </div>
  );
}

function PhotoSlot({ value, onChange, testid }) {
  const inputRef = useRef(null);
  const [uploading, setUploading] = useState(false);
  const handleFile = async (file) => {
    if (!file) return;
    if (file.size > 15 * 1024 * 1024) {
      toast.error(`${file.name}: 15 MB sınırını aşıyor`);
      return;
    }
    setUploading(true);
    const fd = new FormData();
    fd.append("file", file);
    try {
      const r = await api.post("/uploads", fd, { headers: { "Content-Type": "multipart/form-data" } });
      onChange(r.data.id);
    } catch (e) {
      toast.error(e.response?.data?.detail || "Yüklenemedi");
    } finally {
      setUploading(false);
      if (inputRef.current) inputRef.current.value = "";
    }
  };
  return (
    <div className="aspect-[4/3] border-2 border-slate-900 bg-slate-50 relative flex items-center justify-center overflow-hidden" data-testid={testid}>
      {value ? (
        <>
          <img src={authedUrl(value)} alt="" className="w-full h-full object-cover" />
          <button
            type="button"
            onClick={() => { if (window.confirm("Fotoğrafı kaldır?")) onChange(""); }}
            className="absolute top-1 right-1 bg-white/90 rounded-full p-1 hover:bg-rose-100"
            data-testid={`${testid}-remove`}
          >
            <X className="w-3.5 h-3.5 text-rose-700" />
          </button>
        </>
      ) : (
        <button
          type="button"
          onClick={() => inputRef.current?.click()}
          disabled={uploading}
          className="w-full h-full flex flex-col items-center justify-center text-slate-400 hover:bg-amber-50 hover:text-amber-700 transition-colors"
          data-testid={`${testid}-add`}
        >
          {uploading ? <Loader2 className="w-6 h-6 animate-spin" /> : <ImagePlus className="w-6 h-6" />}
          <span className="text-[10px] mt-1 uppercase tracking-wider">
            {uploading ? "Yükleniyor…" : "Fotoğraf ekle"}
          </span>
        </button>
      )}
      <input
        ref={inputRef}
        type="file"
        accept="image/png,image/jpeg,image/webp,image/gif,image/heic,image/heif"
        className="hidden"
        onChange={(e) => handleFile(e.target.files?.[0])}
      />
    </div>
  );
}
