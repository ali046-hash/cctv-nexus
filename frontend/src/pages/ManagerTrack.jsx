import { useCallback, useEffect, useMemo, useState } from "react";
import api from "@/lib/api";
import { useAuth } from "@/contexts/AuthContext";
import { useLookups } from "@/lib/lookups";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import MonthTabs, { currentMonth } from "@/components/MonthTabs";
import { ResponsiveContainer, BarChart, Bar, XAxis, YAxis, Tooltip, ReferenceLine } from "recharts";
import { CalendarClock, FileDown, Plus, Trash2, ChevronLeft, ChevronRight } from "lucide-react";
import { toast } from "sonner";
import PageHeader from "@/components/PageHeader";
import ReportActions from "@/components/ReportActions";
import { SearchBox } from "@/components/ListFilters";
import {
  TR_MONTHS, TR_DAYS, daysInMonth, dayKey, shiftMinutes, managerSummary, fmtHM, fmtShift,
} from "@/lib/managerCalc";

export default function ManagerTrack() {
  const { user } = useAuth();
  const isAdmin = user?.role === "admin";
  const lookups = useLookups();
  const [month, setMonth] = useState(currentMonth());
  const [doc, setDoc] = useState(null);
  const [newName, setNewName] = useState("");
  const [filter, setFilter] = useState("");
  const [chartId, setChartId] = useState(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    setDoc(null);
    api.get(`/manager-shifts/${month}`)
      .then((r) => setDoc(r.data))
      .catch(() => toast.error("Veri yüklenemedi"));
  }, [month]);
  useEffect(() => { load(); }, [load]);

  const managers = useMemo(() => {
    const all = doc?.managers || [];
    const q = filter.trim().toLocaleUpperCase("tr-TR");
    return q ? all.filter((m) => m.name.includes(q)) : all;
  }, [doc, filter]);

  const summaries = useMemo(() => Object.fromEntries((doc?.managers || []).map((m) => [m.id, managerSummary(doc.entries?.[m.id], month)])), [doc, month]);

  useEffect(() => {
    if (doc && (!chartId || !doc.managers.some((m) => m.id === chartId))) setChartId(doc.managers[0]?.id || null);
  }, [doc, chartId]);

  const addManager = async (e) => {
    e?.preventDefault();
    if (!newName.trim()) return;
    try {
      const r = await api.post(`/manager-shifts/${month}/managers`, { name: newName });
      setDoc(r.data);
      setNewName("");
    } catch (err) {
      toast.error(err.response?.data?.detail || "Eklenemedi");
    }
  };

  const removeManager = async (m) => {
    if (!window.confirm(`${m.name} bu aydan çıkarılsın mı? Bu ayki saatleri de silinir.`)) return;
    try {
      const r = await api.delete(`/manager-shifts/${month}/managers/${m.id}`);
      setDoc(r.data);
    } catch (err) {
      toast.error(err.response?.data?.detail || "Silinemedi");
    }
  };

  const move = async (idx, dir) => {
    const ids = doc.managers.map((m) => m.id);
    const j = idx + dir;
    if (j < 0 || j >= ids.length) return;
    [ids[idx], ids[j]] = [ids[j], ids[idx]];
    try {
      const r = await api.put(`/manager-shifts/${month}/order`, { ids });
      setDoc(r.data);
    } catch {
      toast.error("Sıralama kaydedilemedi");
    }
  };

  const setCell = (mid, day, field, value) => {
    setDoc((d) => {
      const entries = { ...(d.entries || {}) };
      const row = { ...(entries[mid] || {}) };
      row[dayKey(day)] = { ...(row[dayKey(day)] || {}), [field]: value };
      entries[mid] = row;
      return { ...d, entries };
    });
  };

  const saveCell = async (mid, day) => {
    const e = doc.entries?.[mid]?.[dayKey(day)] || {};
    try {
      await api.put(`/manager-shifts/${month}/cell`, { manager_id: mid, day, time_in: e.in || "", time_out: e.out || "" });
    } catch (err) {
      toast.error(err.response?.data?.detail || "Kaydedilemedi");
    }
  };

  const downloadPdf = async () => {
    setBusy(true);
    try {
      const r = await api.get(`/manager-shifts/${month}/pdf`, { responseType: "blob" });
      const url = URL.createObjectURL(r.data);
      const a = document.createElement("a");
      a.href = url;
      a.download = `manager_takip_${month}.pdf`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch {
      toast.error("PDF oluşturulamadı");
    } finally {
      setBusy(false);
    }
  };

  const onKey = (e, mid, day, field) => {
    if (e.key !== "Enter") return;
    e.preventDefault();
    const next = document.querySelector(`[data-mt="${mid}-${day + 1}-${field}"]`);
    if (next) next.focus();
  };

  const [y, m] = month.split("-").map(Number);
  const nDays = daysInMonth(month);
  const chartMgr = doc?.managers.find((x) => x.id === chartId);
  const chartData = chartId ? summaries[chartId]?.daily || [] : [];

  return (
    <div className="space-y-5" data-testid="manager-track-page">
      <PageHeader
        icon={CalendarClock}
        eyebrow="Operations · Vardiya"
        title="Manager Takip"
        description={`Manager giriş / çıkış saatleri · ${TR_MONTHS[m - 1]} ${y}`}
        filters={<>
          <SearchBox value={filter} onChange={setFilter} placeholder="Manager ara…" testId="manager-filter" width="14rem" />
          <MonthTabs endpoint="/manager-shifts/months" value={month} onChange={setMonth} />
        </>}
        actions={<>
          <Button variant="outline" size="sm" onClick={downloadPdf} disabled={busy || !doc} data-testid="manager-pdf">
            <FileDown className="w-4 h-4 mr-2" /> {busy ? "Hazırlanıyor…" : "PDF indir"}
          </Button>
          <ReportActions kind="manager-shifts" title={`Manager Takip · ${TR_MONTHS[m - 1]} ${y}`} extra={{ month }} emailOnly />
        </>}
      />

      <form onSubmit={addManager} className="flex items-center gap-2">
        <Input list="mt-managers" value={newName} onChange={(e) => setNewName(e.target.value)}
          placeholder="Manager adı ekle…" className="w-72" data-testid="manager-add-input" />
        <datalist id="mt-managers">{(lookups?.managers || []).map((n) => <option key={n} value={n} />)}</datalist>
        <Button type="submit" className="bg-slate-900 text-white hover:bg-slate-800" data-testid="manager-add-btn">
          <Plus className="w-4 h-4 mr-1" /> Ekle
        </Button>
      </form>

      {!doc ? (
        <div className="text-slate-500 py-10 text-center">Yükleniyor…</div>
      ) : doc.managers.length === 0 ? (
        <div className="border-2 border-dashed border-slate-300 rounded-xl py-12 text-center text-slate-500" data-testid="manager-empty">
          Bu ay için manager eklenmemiş. Yukarıdan isim yazıp <b>Ekle</b>'ye basın.
        </div>
      ) : (
        <>
          {/* Monthly summary (Excel TOTAL / ÇALŞ.GÜN / ORT rows) */}
          <div className="nx-card overflow-x-auto">
            <table className="w-full text-[0.86rem] nx-head" data-testid="manager-summary">
              <thead className="bg-slate-900 text-amber-400 text-xs uppercase">
                <tr>
                  <th className="px-3 py-2 text-left">Manager</th>
                  <th className="px-3 py-2 text-right">Çalışılan Gün</th>
                  <th className="px-3 py-2 text-right">Toplam Süre</th>
                  <th className="px-3 py-2 text-right">Günlük Ortalama</th>
                </tr>
              </thead>
              <tbody>
                {managers.map((mg) => {
                  const s = summaries[mg.id];
                  return (
                    <tr key={mg.id} onClick={() => setChartId(mg.id)}
                      className={`border-t border-slate-200 cursor-pointer ${chartId === mg.id ? "bg-amber-50" : "hover:bg-slate-50"}`}>
                      <td className="px-3 py-1.5 font-semibold">{mg.name}</td>
                      <td className="px-3 py-1.5 text-right tabular-nums">{s.days}</td>
                      <td className="px-3 py-1.5 text-right tabular-nums">{fmtHM(s.total)}</td>
                      <td className="px-3 py-1.5 text-right tabular-nums font-semibold">{s.days ? fmtShift(s.avg) : "—"}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          {/* Daily hours chart (Excel GRAFİK sheet) */}
          {chartMgr && (
            <div className="nx-card p-5" data-testid="manager-chart">
              <div className="text-[0.72rem] font-semibold uppercase tracking-[0.14em] text-slate-500 mb-3">
                {chartMgr.name} · Günlük Çalışma Süresi (saat)
              </div>
              <ResponsiveContainer width="100%" height={200}>
                <BarChart data={chartData}>
                  <XAxis dataKey="day" tick={{ fontSize: 11, fill: "rgb(var(--nx-muted))" }} stroke="rgb(var(--nx-border))" />
                  <YAxis tick={{ fontSize: 11, fill: "rgb(var(--nx-muted))" }} width={32} stroke="rgb(var(--nx-border))" />
                  <Tooltip formatter={(v, _n, p) => fmtShift(p.payload.mins)} labelFormatter={(d) => `${d} ${TR_MONTHS[m - 1]}`}
                           contentStyle={{ background: "rgb(var(--nx-surface))", border: "1px solid rgb(var(--nx-border))", borderRadius: 10, color: "rgb(var(--nx-text))" }}
                           cursor={{ fill: "rgb(var(--nx-gold) / 0.08)" }} />
                  {summaries[chartId]?.days > 0 && <ReferenceLine y={+(summaries[chartId].avg / 60).toFixed(2)} stroke="rgb(var(--nx-gold))" strokeDasharray="4 3" />}
                  <Bar dataKey="hours" fill="rgb(var(--c-sky-500))" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}

          {/* Daily grid (Excel sheet layout) */}
          <div className="nx-card overflow-x-auto" data-testid="manager-grid">
            <table className="text-xs border-collapse">
              <thead>
                <tr className="bg-slate-900 text-amber-400">
                  <th className="sticky left-0 z-10 bg-slate-900 px-2 py-2 min-w-[86px]" rowSpan={2}>TARİH</th>
                  {managers.map((mg) => {
                    const idx = doc.managers.findIndex((x) => x.id === mg.id);
                    return (
                      <th key={mg.id} colSpan={3} className="px-2 py-1.5 border-l border-slate-700 whitespace-nowrap">
                        <div className="flex items-center justify-center gap-1">
                          {!filter && <button onClick={() => move(idx, -1)} className="text-slate-500 hover:text-white" title="Sola taşı"><ChevronLeft className="w-3.5 h-3.5" /></button>}
                          <span>{mg.name}</span>
                          {!filter && <button onClick={() => move(idx, 1)} className="text-slate-500 hover:text-white" title="Sağa taşı"><ChevronRight className="w-3.5 h-3.5" /></button>}
                          {isAdmin && <button onClick={() => removeManager(mg)} className="text-slate-500 hover:text-rose-400 ml-1" title="Çıkar" data-testid={`manager-remove-${mg.id}`}><Trash2 className="w-3.5 h-3.5" /></button>}
                        </div>
                      </th>
                    );
                  })}
                </tr>
                <tr className="bg-slate-100 text-slate-700">
                  {managers.map((mg) => (
                    <FragmentHead key={mg.id} />
                  ))}
                </tr>
              </thead>
              <tbody>
                {Array.from({ length: nDays }, (_, i) => i + 1).map((d) => {
                  const wd = new Date(y, m - 1, d).getDay();
                  const weekend = wd === 0 || wd === 6;
                  return (
                    <tr key={d} className={`border-t border-slate-200 ${weekend ? "bg-rose-50/40" : ""}`}>
                      <td className={`sticky left-0 z-10 px-2 py-0.5 font-mono whitespace-nowrap ${weekend ? "bg-rose-50 text-rose-700" : "bg-white"}`}>
                        {dayKey(d)}.{String(m).padStart(2, "0")} <span className="text-slate-400">{TR_DAYS[wd]}</span>
                      </td>
                      {managers.map((mg) => {
                        const e = doc.entries?.[mg.id]?.[dayKey(d)] || {};
                        const mins = shiftMinutes(e);
                        return ["in", "out"].map((f) => (
                          <td key={`${mg.id}-${f}`} className={`p-0.5 ${f === "in" ? "border-l border-slate-300" : ""}`}>
                            <input type="time" value={e[f] || ""}
                              onChange={(ev) => setCell(mg.id, d, f, ev.target.value)}
                              onBlur={() => saveCell(mg.id, d)}
                              onKeyDown={(ev) => onKey(ev, mg.id, d, f)}
                              data-mt={`${mg.id}-${d}-${f}`}
                              data-testid={`mt-${mg.id}-${d}-${f}`}
                              className="w-[76px] h-7 px-1 border border-slate-200 rounded-sm tabular-nums focus:outline-none focus:ring-2 focus:ring-amber-400" />
                          </td>
                        )).concat(
                          <td key={`${mg.id}-ort`} className="px-2 text-center tabular-nums font-semibold bg-slate-50">
                            {e.in || e.out ? fmtShift(mins) : ""}
                          </td>,
                        );
                      })}
                    </tr>
                  );
                })}
              </tbody>
              <tfoot className="bg-amber-50 font-semibold">
                <tr className="border-t-2 border-slate-900">
                  <td className="sticky left-0 bg-amber-50 px-2 py-1.5">TOTAL</td>
                  {managers.map((mg) => <td key={mg.id} colSpan={3} className="text-center tabular-nums border-l border-slate-300">{fmtHM(summaries[mg.id].total)}</td>)}
                </tr>
                <tr className="border-t border-amber-200">
                  <td className="sticky left-0 bg-amber-50 px-2 py-1.5">ÇALŞ.GÜN</td>
                  {managers.map((mg) => <td key={mg.id} colSpan={3} className="text-center tabular-nums border-l border-slate-300">{summaries[mg.id].days}</td>)}
                </tr>
                <tr className="border-t border-amber-200">
                  <td className="sticky left-0 bg-amber-50 px-2 py-1.5">ORT</td>
                  {managers.map((mg) => <td key={mg.id} colSpan={3} className="text-center tabular-nums border-l border-slate-300">{summaries[mg.id].days ? fmtShift(summaries[mg.id].avg) : "—"}</td>)}
                </tr>
              </tfoot>
            </table>
          </div>
        </>
      )}
    </div>
  );
}

function FragmentHead() {
  return (
    <>
      <th className="px-1 py-1 border-l border-slate-300 font-semibold">GİRİŞ</th>
      <th className="px-1 py-1 font-semibold">ÇIKIŞ</th>
      <th className="px-1 py-1 font-semibold">ORT</th>
    </>
  );
}
