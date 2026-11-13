import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import StatCard, { STAT_ICONS } from "@/components/StatCard";
import api from "@/lib/api";
import { useAuth } from "@/contexts/AuthContext";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Plus, ShieldAlert, Trash2, Download, MapPin } from "lucide-react";
import { toast } from "sonner";
import { TID } from "@/constants/testIds";
import MonthTabs, { currentMonth } from "@/components/MonthTabs";
import PageHeader from "@/components/PageHeader";
import ReportActions from "@/components/ReportActions";
import { DateRange, SearchBox, filterParams, highlight, useDebounced } from "@/components/ListFilters";

function Correct({ value }) {
  if (value === "Yes") return <span className="nx-badge nx-badge-success">Doğru</span>;
  if (value === "No") return <span className="nx-badge nx-badge-danger">Hatalı</span>;
  return <span className="nx-badge nx-badge-neutral plain">—</span>;
}

export default function Incidents() {
  const [rows, setRows] = useState([]);
  const [month, setMonth] = useState(currentMonth());
  const [q, setQ] = useState("");
  const [range, setRange] = useState({ from: "", to: "" });
  const [downloading, setDownloading] = useState(false);
  const [loading, setLoading] = useState(true);
  const navigate = useNavigate();
  const { user } = useAuth();
  const isAdmin = user?.role === "admin";
  const dq = useDebounced(q);
  const rangeOn = Boolean(range.from || range.to);

  const load = useCallback(() => {
    const p = filterParams({ q: dq, from: range.from, to: range.to });
    if (!rangeOn) {
      if (!month) return;
      p.set("month", month);
    }
    setLoading(true);
    api.get(`/incidents?${p.toString()}`)
      .then((r) => setRows(r.data))
      .catch(() => setRows([]))
      .finally(() => setLoading(false));
  }, [dq, range.from, range.to, rangeOn, month]);
  useEffect(() => { load(); }, [load]);

  const del = async (id) => {
    if (!window.confirm("Bu rapor silinsin mi?")) return;
    await api.delete(`/incidents/${id}`);
    toast.success("Silindi");
    load();
  };

  const downloadMonthly = async () => {
    if (!month) return;
    setDownloading(true);
    try {
      const r = await api.get(`/incidents/monthly-excel?month=${month}`, { responseType: "blob" });
      const url = URL.createObjectURL(r.data);
      const a = document.createElement("a");
      a.href = url;
      a.download = `incidents_${month}.pdf`;
      a.click();
      URL.revokeObjectURL(url);
      toast.success(`${month} aylık raporu indirildi`);
    } catch (e) {
      toast.error("İndirme başarısız");
    } finally {
      setDownloading(false);
    }
  };

  const stats = rows.reduce(
    (acc, r) => {
      acc.total += 1;
      if (r.correct === "Yes") acc.correct += 1;
      if (r.correct === "No") acc.wrong += 1;
      acc.value += Number(r.value || 0);
      return acc;
    },
    { total: 0, correct: 0, wrong: 0, value: 0 }
  );

  return (
    <div className="space-y-6">
      <PageHeader
        icon={ShieldAlert}
        eyebrow="Surveillance · Olay kayıtları"
        title="Incident Reports"
        description="Bütün iş istasyonlarından kaydedilen olay raporları."
        filters={<>
          <SearchBox value={q} onChange={setQ} placeholder="Ara: konu, konum, açıklama…" testId="incident-search" />
          <DateRange from={range.from} to={range.to} onChange={setRange} testId="incident-dates" />
        </>}
        actions={<>
          <ReportActions kind="incidents" title="Incident Raporları" filters={{ q: dq, ...range }} extra={rangeOn ? {} : { month }} />
          {!rangeOn && (
            <Button variant="outline" size="sm" onClick={downloadMonthly} disabled={downloading || rows.length === 0} data-testid="incidents-monthly-download">
              <Download className="w-4 h-4 mr-2" /> {downloading ? "İndiriliyor…" : "Aylık rapor"}
            </Button>
          )}
          <Button data-testid={TID.newIncidentBtn} onClick={() => navigate("/incidents/new")} className="bg-slate-900 text-white hover:bg-slate-800">
            <Plus className="w-4 h-4 mr-2" /> New Report
          </Button>
        </>}
      />

      <div className="flex items-center justify-between gap-4 flex-wrap">
        {rangeOn
          ? <span className="nx-badge nx-badge-gold" data-testid="range-active">Tarih aralığı: {range.from || "…"} – {range.to || "…"}</span>
          : <MonthTabs endpoint="/incidents/months" value={month} onChange={setMonth} />}
        <div className="text-[0.82rem] text-slate-500" data-testid="incident-count">
          {loading ? "Yükleniyor…" : <><b className="text-slate-900">{rows.length}</b> kayıt{dq.trim().length >= 2 ? <> · “{dq.trim()}” araması</> : null}</>}
        </div>
      </div>

      <div className="grid grid-cols-4 gap-4">
        <StatCard label="Toplam rapor" value={stats.total} tint="blue" icon={STAT_ICONS.FileText} testId="stat-Toplam Rapor" />
        <StatCard label="Doğru (Yes)" value={stats.correct} tint="emerald" icon={STAT_ICONS.CheckCircle2} testId="stat-Correct (Yes)" />
        <StatCard label="Hatalı (No)" value={stats.wrong} tint="red" icon={STAT_ICONS.XCircle} testId="stat-Correct (No)" />
        <StatCard label="Toplam tutar" value={stats.value.toLocaleString("tr-TR")} tint="amber" icon={STAT_ICONS.Coins} testId="stat-Toplam Tutar" />
      </div>

      <Card className="overflow-hidden">
        <CardContent className="p-0">
          <div className="overflow-x-auto">
            <table className="w-full text-[0.86rem] nx-table">
              <thead>
                <tr>
                  <th className="px-5 py-3.5 text-left w-24">Kayıt No</th>
                  <th className="px-4 py-3.5 text-left">Tarih</th>
                  <th className="px-4 py-3.5 text-left">Konum</th>
                  <th className="px-4 py-3.5 text-left">Konu</th>
                  <th className="px-4 py-3.5 text-right">Tutar</th>
                  <th className="px-4 py-3.5 text-left">Durum</th>
                  <th className="px-4 py-3.5 text-left">Kaydeden</th>
                  <th className="px-4 py-3.5 w-12" />
                </tr>
              </thead>
              <tbody>
                {!loading && rows.length === 0 && (
                  <tr>
                    <td colSpan="8" className="text-center text-slate-500 py-16">
                      {rangeOn || dq ? "Bu filtrelerle kayıt bulunamadı." : "Bu ay için henüz kayıt yok."}
                    </td>
                  </tr>
                )}
                {rows.map((r) => (
                  <tr key={r.id} data-testid={TID.incidentRow} className="border-t border-slate-100 cursor-pointer" onClick={() => navigate(`/incidents/${r.id}`)}>
                    <td className="px-5 py-3.5">
                      <span className="font-mono font-bold text-slate-900 tracking-tight">#{String(r.report_no).padStart(2, "0")}</span>
                    </td>
                    <td className="px-4 py-3.5 whitespace-nowrap">
                      <div className="font-medium text-slate-800 nx-num">{r.date || "—"}</div>
                      <div className="text-[0.74rem] text-slate-500 nx-num">{r.time || ""}</div>
                    </td>
                    <td className="px-4 py-3.5">
                      {r.location ? <span className="inline-flex items-center gap-1.5 text-slate-700"><MapPin className="w-3.5 h-3.5 text-slate-400" />{highlight(r.location, dq)}</span> : <span className="text-slate-400">—</span>}
                    </td>
                    <td className="px-4 py-3.5 max-w-[34rem]">
                      <div className="font-semibold text-slate-900 truncate">{highlight(r.subject, dq) || "—"}</div>
                      {r.explanation && <div className="text-[0.76rem] text-slate-500 truncate">{highlight(r.explanation, dq)}</div>}
                    </td>
                    <td className="px-4 py-3.5 text-right nx-num font-semibold text-slate-800">
                      {r.value ? Number(r.value).toLocaleString("tr-TR") : <span className="text-slate-400">—</span>}
                    </td>
                    <td className="px-4 py-3.5"><Correct value={r.correct} /></td>
                    <td className="px-4 py-3.5 text-[0.8rem] text-slate-600">{r.created_by}</td>
                    <td className="px-4 py-3.5 text-right">
                      {isAdmin && (
                        <button data-testid={`incident-delete-${r.id}`} onClick={(e) => { e.stopPropagation(); del(r.id); }}
                                className="p-1.5 rounded-md text-slate-400 hover:text-red-600 hover:bg-red-50" title="Sil" aria-label="Sil">
                          <Trash2 className="w-4 h-4" />
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
