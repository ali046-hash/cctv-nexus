import { useEffect, useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useAutosave } from "@/lib/autosave";
import api, { API } from "@/lib/api";
import { useLookups } from "@/lib/lookups";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Card, CardContent } from "@/components/ui/card";
import { Textarea } from "@/components/ui/textarea";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Save, Copy, Mail, Send, FileSpreadsheet, ArrowLeft, Plus, X, ShieldAlert } from "lucide-react";
import { toast } from "sonner";
import { TID } from "@/constants/testIds";
import SendEmailDialog from "@/components/SendEmailDialog";
import ImageUploader from "@/components/ImageUploader";

const todayStr = () => new Date().toISOString().slice(0, 10);
const nowStr = () => new Date().toTimeString().slice(0, 5);

const ROLE_MAP = {
  "Manager": "managers",
  "Pitboss": "pit_bosses",
  "Inspector": "pit_bosses",
  "Dealer": "dealers",
  "Dealer İnspector": "dealers",
  "Guest": "team_members",
};
const namesForRole = (role, lookups) => {
  const key = ROLE_MAP[role];
  if (!role) return [];
  if (key && lookups[key]) return lookups[key];
  return [];
};

const EMPTY = {
  location: "",
  date: todayStr(),
  time: nowStr(),
  subject: "",
  value: "",
  correct: "",
  parties: [
    { role: "Manager", name: "" },
    { role: "Pitboss", name: "" },
    { role: "Inspector", name: "" },
    { role: "Dealer", name: "" },
    { role: "Guest", name: "" },
  ],
  explanation: "",
  team_member: "",
  images: [],
};

export default function IncidentForm() {
  const { id } = useParams();
  const navigate = useNavigate();
  const isNew = !id || id === "new";
  const lookups = useLookups();
  const [form, setForm] = useState(EMPTY);
  const [report, setReport] = useState(null); // saved report (for export/copy)
  const [loading, setLoading] = useState(false);
  const [emailOpen, setEmailOpen] = useState(false);

  useEffect(() => {
    if (isNew) return;
    api.get(`/incidents/${id}`).then((r) => {
      setReport(r.data);
      setForm({
        location: r.data.location || "",
        date: r.data.date || todayStr(),
        time: r.data.time || nowStr(),
        subject: r.data.subject || "",
        value: r.data.value ?? "",
        correct: r.data.correct || "",
        parties: r.data.parties?.length ? r.data.parties : EMPTY.parties,
        explanation: r.data.explanation || "",
        team_member: r.data.team_member || "",
        images: r.data.images || [],
      });
    }).catch((err) => {
      if (err.response?.status === 404) {
        toast.error("Record not found — it may have been deleted.");
        navigate("/incidents", { replace: true });
      } else {
        toast.error("Failed to load record");
      }
    });
  }, [id, isNew, navigate]);

  const update = (k, v) => setForm((f) => ({ ...f, [k]: v }));
  const updateParty = (i, k, v) =>
    setForm((f) => {
      const arr = [...f.parties];
      arr[i] = { ...arr[i], [k]: v };
      return { ...f, parties: arr };
    });
  const addParty = () => setForm((f) => ({ ...f, parties: [...f.parties, { role: "", name: "" }] }));
  const removeParty = (i) =>
    setForm((f) => ({ ...f, parties: f.parties.filter((_, idx) => idx !== i) }));

  const save = async ({ auto = false } = {}) => {
    setLoading(true);
    try {
      const payload = { ...form, value: Number(form.value) || 0 };
      const resp = isNew
        ? await api.post("/incidents", payload)
        : await api.put(`/incidents/${id}`, payload);
      setReport(resp.data);
      toast.success(auto ? "Otomatik kaydedildi" : isNew ? "Saved" : "Updated");
      if (isNew) navigate(`/incidents/${resp.data.id}`, { replace: true });
    } catch (e) {
      toast.error("Save failed");
    } finally {
      setLoading(false);
    }
  };

  const reportText = useMemo(() => {
    const r = report || form;
    const partyLines = (r.parties || [])
      .filter((p) => p.role || p.name)
      .map((p) => `  ${p.role}: ${p.name}`)
      .join("\n");
    return [
      "SURVEILLANCE INCIDENT REPORT",
      `Report No: ${report?.report_no ? String(report.report_no).padStart(2, "0") : "(new)"}`,
      "",
      `Location:   ${r.location}`,
      `Date:       ${r.date}`,
      `Time:       ${r.time}`,
      `Subject:    ${r.subject}`,
      `Value:      ${r.value}`,
      `Correct:    ${r.correct}`,
      "",
      partyLines || "",
      "",
      "EXPLANATION",
      "-----------",
      r.explanation || "",
      "",
      `Team Member: ${r.team_member || ""}`,
    ].join("\n");
  }, [report, form]);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(reportText);
      toast.success("Copied to clipboard");
    } catch {
      toast.error("Copynamadı");
    }
  };

  const mailto = () => {
    const subject = `Incident Report #${report?.report_no || ""} - ${form.subject}`;
    const url = `mailto:?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(reportText)}`;
    window.location.href = url;
  };

  const [pdfBusy, setPdfBusy] = useState(false);
  const exportExcel = async () => {
    if (!report?.id) {
      toast.error("Save first");
      return;
    }
    setPdfBusy(true);
    try {
      await api.put(`/incidents/${report.id}`, { ...form, value: Number(form.value) || 0 });
      const r = await api.get(`/incidents/${report.id}/excel`, { responseType: "blob" });
      const link = document.createElement("a");
      link.href = window.URL.createObjectURL(r.data);
      link.download = `incident_${String(report.report_no).padStart(2, "0")}.pdf`;
      link.click();
      toast.success("PDF indirildi");
    } catch {
      toast.error("PDF oluşturulamadı");
    } finally {
      setPdfBusy(false);
    }
  };

  const autosaveRef = useAutosave(save);
  if (!lookups) return <div className="text-slate-500">Loading…</div>;


  return (
    <div className="space-y-6" ref={autosaveRef}>
      <div className="flex items-center justify-between gap-4">
        <div>
          <button
            onClick={() => navigate("/incidents")}
            className="text-sm text-slate-500 hover:text-slate-900 inline-flex items-center gap-1"
          >
            <ArrowLeft className="w-4 h-4" /> Back
          </button>
          <h1 className="text-3xl font-semibold mt-1 flex items-center gap-3"><ShieldAlert className="w-6 h-6" />
            {isNew ? "New Incident Report" : `Incident Report #${report?.report_no ? String(report.report_no).padStart(2, "0") : ""}`}
          </h1>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button data-testid={TID.incidentSave} onClick={save} disabled={loading} className="bg-slate-900 text-white hover:bg-slate-800">
            <Save className="w-4 h-4 mr-2" /> {isNew ? "Save" : "Update"}
          </Button>
          <Button data-testid={TID.incidentCopy} onClick={copy} variant="outline">
            <Copy className="w-4 h-4 mr-2" /> Copy
          </Button>
          <Button data-testid={TID.incidentMail} onClick={mailto} variant="outline">
            <Mail className="w-4 h-4 mr-2" /> Mailto
          </Button>
          <Button
            data-testid="incident-send-mail-btn"
            onClick={() => {
              if (!report?.id) {
                toast.error("Save first");
                return;
              }
              setEmailOpen(true);
            }}
            className="bg-emerald-600 text-white hover:bg-emerald-700"
          >
            <Send className="w-4 h-4 mr-2" /> Send Mail
          </Button>
          <Button data-testid={TID.incidentExcel} onClick={exportExcel} disabled={pdfBusy} variant="outline">
            <FileSpreadsheet className="w-4 h-4 mr-2" /> {pdfBusy ? "Hazırlanıyor…" : "PDF"}
          </Button>
        </div>
      </div>

      <Card className="border-slate-200">
        <CardContent className="pt-6">
          <div className="text-center mb-4">
            <div className="inline-block bg-slate-900 text-amber-400 px-6 py-2 rounded">
              <span className="text-lg font-semibold tracking-wider">SURVEILLANCE INCIDENT REPORT</span>
            </div>
            {report?.report_no && (
              <div className="text-3xl font-bold mt-3">{String(report.report_no).padStart(2, "0")}</div>
            )}
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            {/* Left column */}
            <div className="space-y-3">
              <Field label="Location">
                <Input
                  data-testid={TID.incidentLocation}
                  list="loc-list"
                  value={form.location}
                  onChange={(e) => update("location", e.target.value)}
                  placeholder="e.g. AR-3, BJ-1, CAGE"
                />
                <datalist id="loc-list">
                  {lookups.locations.map((l) => <option key={l} value={l} />)}
                </datalist>
              </Field>
              <Field label="Date">
                <Input
                  data-testid={TID.incidentDate}
                  type="date"
                  value={form.date}
                  onChange={(e) => update("date", e.target.value)}
                />
              </Field>
              <Field label="Time">
                <Input
                  data-testid={TID.incidentTime}
                  type="time"
                  value={form.time}
                  onChange={(e) => update("time", e.target.value)}
                />
              </Field>
              <Field label="Subject">
                <Select value={form.subject} onValueChange={(v) => update("subject", v)}>
                  <SelectTrigger data-testid={TID.incidentSubject}>
                    <SelectValue placeholder="Select Subject" />
                  </SelectTrigger>
                  <SelectContent className="max-h-72">
                    {lookups.subjects.map((s) => (
                      <SelectItem key={s} value={s}>{s}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </Field>
              <Field label="Value">
                <Input
                  data-testid={TID.incidentValue}
                  type="number"
                  step="0.01"
                  value={form.value}
                  onChange={(e) => update("value", e.target.value)}
                />
              </Field>
              <Field label="Correct">
                <Select value={form.correct} onValueChange={(v) => update("correct", v)}>
                  <SelectTrigger
                    data-testid={TID.incidentCorrect}
                    className={
                      form.correct === "Yes"
                        ? "bg-emerald-50 border-emerald-300 text-emerald-800 font-semibold focus:ring-emerald-200"
                        : form.correct === "No"
                        ? "bg-rose-50 border-rose-300 text-rose-800 font-semibold focus:ring-rose-200"
                        : ""
                    }
                  >
                    <SelectValue placeholder="Select" />
                  </SelectTrigger>
                  <SelectContent>
                    {lookups.correct_options.map((s) => (
                      <SelectItem key={s} value={s}>{s}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </Field>
            </div>

            {/* Right column - parties */}
            <div className="space-y-3">
              <div className="flex justify-between items-center">
                <Label className="text-sm font-medium">Personnel & Guest</Label>
                <Button type="button" size="sm" variant="ghost" onClick={addParty}>
                  <Plus className="w-3 h-3 mr-1" /> Add Row
                </Button>
              </div>
              {form.parties.map((p, i) => (
                <div key={i} className="grid grid-cols-[140px_1fr_auto] gap-2 items-center">
                  <Select value={p.role} onValueChange={(v) => updateParty(i, "role", v)}>
                    <SelectTrigger className="bg-slate-100">
                      <SelectValue placeholder="Role" />
                    </SelectTrigger>
                    <SelectContent>
                      {lookups.incident_roles.map((r) => (
                        <SelectItem key={r} value={r}>{r}</SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                  <Input
                    list={`names-${i}`}
                    value={p.name}
                    onChange={(e) => updateParty(i, "name", e.target.value)}
                    placeholder="Name (type or pick)"
                  />
                  <datalist id={`names-${i}`}>
                    {namesForRole(p.role, lookups).map((n) => (
                      <option key={n} value={n} />
                    ))}
                  </datalist>
                  <button
                    onClick={() => removeParty(i)}
                    type="button"
                    className="p-1 text-slate-400 hover:text-red-600"
                  >
                    <X className="w-4 h-4" />
                  </button>
                </div>
              ))}
            </div>
          </div>

          {/* Explanation */}
          <div className="mt-6">
            <Label className="text-sm font-medium">EXPLANATION</Label>
            <Textarea
              data-testid={TID.incidentExplanation}
              rows={8}
              value={form.explanation}
              onChange={(e) => update("explanation", e.target.value)}
              placeholder="Detailed description of the incident…"
              className="mt-1 text-sm leading-relaxed"
            />
          </div>

          {/* Photos */}
          <div className="mt-6">
            <ImageUploader
              value={form.images}
              onChange={(ids) => update("images", ids)}
              label="Fotoğraflar / Ekler"
            />
          </div>

          {/* Team member */}
          <div className="mt-6 max-w-sm">
            <Label className="text-sm font-medium">Surveillance Team Member</Label>
            <Select value={form.team_member} onValueChange={(v) => update("team_member", v)}>
              <SelectTrigger data-testid={TID.incidentTeam}>
                <SelectValue placeholder="Signature" />
              </SelectTrigger>
              <SelectContent>
                {lookups.team_members.map((s) => (
                  <SelectItem key={s} value={s}>{s}</SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        </CardContent>
      </Card>

      <SendEmailDialog
        open={emailOpen}
        onOpenChange={setEmailOpen}
        defaultSubject={`Incident Report #${report?.report_no ? String(report.report_no).padStart(2, "0") : ""} - ${form.subject}`}
        defaultBody={reportText}
        kind="incident"
        recordId={report?.id}
      />
    </div>
  );
}

function Field({ label, children }) {
  return (
    <div className="grid grid-cols-[120px_1fr] items-center gap-3">
      <Label className="text-xs uppercase tracking-wider text-slate-600 font-semibold bg-slate-100 px-3 py-2 rounded">
        {label}
      </Label>
      <div>{children}</div>
    </div>
  );
}
