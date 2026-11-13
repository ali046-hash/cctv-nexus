import { useCallback, useEffect, useMemo, useState } from "react";
import api from "@/lib/api";
import { useLookups } from "@/lib/lookups";
import { tableCalc } from "@/lib/cashCalc";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import MonthTabs, { currentMonth, TR_MONTHS } from "@/components/MonthTabs";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { ResponsiveContainer, BarChart, Bar, XAxis, YAxis, Tooltip, Cell, ReferenceLine } from "recharts";
import { TrendingUp, FileDown, ArrowUpRight, ArrowDownRight, AlertTriangle, Calendar } from "lucide-react";
import { toast } from "sonner";
import PageHeader from "@/components/PageHeader";
import ReportActions from "@/components/ReportActions";
import { SearchBox } from "@/components/ListFilters";

// Unusual-entry check: a day's visitor count is compared with the median of the
// other entered days (this month + previous month). Below LOW× or above HIGH× → warning.
const ANOMALY_LOW = 0.5;
const ANOMALY_HIGH = 2;
const ANOMALY_MIN_REF_DAYS = 5;

const median = (arr) => {
  const s = [...arr].sort((a, b) => a - b);
  const m = Math.floor(s.length / 2);
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
};

const anomalyOf = (count, ref) => {
  if (!count || !ref) return null;
  if (count < ref * ANOMALY_LOW) return "low";
  if (count > ref * ANOMALY_HIGH) return "high";
  return null;
};

const anomalyText = (date, count, kind, ref) =>
  `${date}: ${count} ziyaretçi alışılmadık derecede ${kind === "low" ? "düşük" : "yüksek"} (normalde ≈ ${Math.round(ref)}). Lütfen kontrol edin.`;

const money = (n, d = 0) => Number(n || 0).toLocaleString("tr-TR", { minimumFractionDigits: d, maximumFractionDigits: d });

const cashResult = (doc, lookups) => {
  let r = 0;
  (doc.tables || []).forEach((t) => {
    const c = tableCalc(t, lookups, doc.rates || {});
    r += (c.difference || 0) + (c.drop || 0);
  });
  return r + (Number(doc.slot_result) || 0) + (Number(doc.cash_game_result) || 0);
};

const prevMonth = (m) => {
  const [y, mo] = m.split("-").map(Number);
  const d = new Date(y, mo - 2, 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
};

const fetchMonth = async (month) => {
  const [c, v] = await Promise.all([
    api.get("/cashcounts", { params: { month, full: true } }),
    api.get("/visitors", { params: { month } }),
  ]);
  return { cash: c.data, visitors: Object.fromEntries(v.data.map((x) => [x.date, x.count])) };
};

const buildRows = (month, cash, visitors, lookups) => {
  const [y, m] = month.split("-").map(Number);
  const byDate = {};
  cash.forEach((d) => { byDate[d.date] = (byDate[d.date] || 0) + cashResult(d, lookups); });
  return Array.from({ length: new Date(y, m, 0).getDate() }, (_, i) => {
    const date = `${month}-${String(i + 1).padStart(2, "0")}`;
    const count = Number(visitors[date]) || 0;
    const result = byDate[date];
    const avg = count > 0 && result !== undefined ? result / count : null;
    return { date, day: i + 1, count, result, avg };
  });
};

const summarize = (rows) => {
  const filled = rows.filter((r) => r.avg !== null);
  const fv = filled.reduce((s, r) => s + r.count, 0);
  const result = filled.reduce((s, r) => s + r.result, 0);
  return { visitors: rows.reduce((s, r) => s + r.count, 0), filledVisitors: fv, result, avg: fv ? result / fv : 0, hasData: fv > 0 };
};

const avgText = (v) => {
  return `$${money(v, 2)}`;
};

export default function VisitorTrend() {
  const lookups = useLookups();
  const [view, setView] = useState("month");
  const [month, setMonth] = useState(currentMonth());
  const [q, setQ] = useState("");

  const pickMonth = (m) => { setMonth(m); setView("month"); };

  return (
    <div className="space-y-5" data-testid="visitor-trend-page">
      <PageHeader
        icon={TrendingUp}
        eyebrow="Operations · Ziyaretçi"
        title="Player Visit"
        description="Günlük ziyaretçi sayısı ve kişi başı kazanç / kayıp"
        filters={<>
          {view === "month" && <SearchBox value={q} onChange={setQ} placeholder="Gün ara (ör. 05 ya da 11-05)…" testId="visitor-search" width="15rem" />}
          {view === "month" && <MonthTabs endpoint="/cashcounts/months" value={month} onChange={setMonth} />}
          <div className="inline-flex rounded-xl border border-slate-200 bg-slate-100 p-1" data-testid="visitor-view-toggle">
            {[["month", "Aylık"], ["year", "Yıllık"]].map(([k, label]) => (
              <button key={k} type="button" onClick={() => setView(k)} data-testid={`visitor-view-${k}`}
                className={`px-4 h-8 text-[0.82rem] rounded-lg font-semibold transition ${view === k ? "bg-white text-slate-900 shadow-sm ring-1 ring-amber-500/40" : "text-slate-500 hover:text-slate-800"}`}>
                {label}
              </button>
            ))}
          </div>
        </>}
      />
      {view === "month"
        ? <MonthlyView lookups={lookups} month={month} q={q} />
        : <YearlyView lookups={lookups} initialYear={month.slice(0, 4)} onPickMonth={pickMonth} />}
    </div>
  );
}

const CHART_TOOLTIP = {
  contentStyle: { background: "rgb(var(--nx-surface))", border: "1px solid rgb(var(--nx-border))", borderRadius: 10, color: "rgb(var(--nx-text))" },
  cursor: { fill: "rgb(var(--nx-gold) / 0.08)" },
};
const AXIS = { tick: { fontSize: 11, fill: "rgb(var(--nx-muted))" }, stroke: "rgb(var(--nx-border))" };

function MonthlyView({ lookups, month, q }) {
  const [cur, setCur] = useState({ cash: [], visitors: {} });
  const [prev, setPrev] = useState({ cash: [], visitors: {} });
  const visitors = cur.visitors;

  const load = useCallback(async () => {
    const [a, b] = await Promise.all([fetchMonth(month), fetchMonth(prevMonth(month))]);
    setCur(a); setPrev(b);
  }, [month]);

  useEffect(() => { load().catch(() => toast.error("Veri yüklenemedi")); }, [load]);

  const rows = useMemo(() => (lookups ? buildRows(month, cur.cash, cur.visitors, lookups) : []), [cur, lookups, month]);
  const prevSum = useMemo(() => summarize(lookups ? buildRows(prevMonth(month), prev.cash, prev.visitors, lookups) : []), [prev, lookups, month]);
  const sum = summarize(rows);

  // Reference "normal" count for a date = median of the other non-zero days (this + previous month)
  const refFor = useCallback((date) => {
    const vals = [...Object.entries(cur.visitors), ...Object.entries(prev.visitors)]
      .filter(([d, c]) => d !== date && Number(c) > 0)
      .map(([, c]) => Number(c));
    return vals.length >= ANOMALY_MIN_REF_DAYS ? median(vals) : null;
  }, [cur.visitors, prev.visitors]);

  const save = async (date, value) => {
    const count = Math.max(0, Math.round(Number(value) || 0));
    if (count === (Number(visitors[date]) || 0)) return;
    setCur((c) => ({ ...c, visitors: { ...c.visitors, [date]: count } }));
    const ref = refFor(date);
    const kind = anomalyOf(count, ref);
    if (kind) toast.warning(anomalyText(date, count, kind, ref), { duration: 8000 });
    try { await api.put(`/visitors/${date}`, { count }); } catch { toast.error("Kaydedilemedi"); }
  };

  const downloadPdf = async () => {
    try {
      const r = await api.post("/visitors/pdf", { month, rows, summary: sum }, { responseType: "blob" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(r.data);
      a.download = `player_visit_${month}.pdf`;
      a.click();
    } catch { toast.error("PDF oluşturulamadı"); }
  };

  const totalVisitors = sum.visitors, totalResult = sum.result, monthAvg = sum.avg;

  return (
    <div className="space-y-5">
      <div className="nx-toolbar">
        <Button variant="outline" size="sm" onClick={downloadPdf} data-testid="visitor-pdf"><FileDown className="w-4 h-4 mr-2" /> PDF indir</Button>
        <ReportActions kind="visitors" title={`Player Visit · ${month}`} extra={{ month }} emailOnly />
      </div>

      <div className="grid grid-cols-4 gap-4">
        <Summary label="Toplam Ziyaretçi" value={money(totalVisitors)} testid="visitor-total" />
        <Summary label="Toplam Result" value={`$${money(totalResult)}`} neg={totalResult < 0} testid="visitor-total-result" />
        <Summary label="Aylık Kişi Başı Ortalama" value={avgText(monthAvg)} neg={monthAvg < 0} testid="visitor-month-avg" />
        <Compare cur={sum} prev={prevSum} />
      </div>

      <div className="nx-card p-5" data-testid="visitor-chart">
        <div className="text-[0.72rem] font-semibold uppercase tracking-[0.14em] text-slate-500 mb-3">Kişi Başı Kazanç / Kayıp ($)</div>
        <ResponsiveContainer width="100%" height={200}>
          <BarChart data={rows.map((r) => ({ day: r.day, avg: r.avg ?? 0 }))}>
            <XAxis dataKey="day" {...AXIS} />
            <YAxis {...AXIS} width={56} />
            <Tooltip formatter={(v) => avgText(v)} labelFormatter={(d) => `Gün ${d}`} {...CHART_TOOLTIP} />
            <ReferenceLine y={0} stroke="rgb(var(--nx-border-strong))" />
            <Bar dataKey="avg" radius={[3, 3, 0, 0]}>
              {rows.map((r) => <Cell key={r.date} fill={(r.avg ?? 0) >= 0 ? "rgb(var(--c-emerald-500))" : "rgb(var(--c-rose-500))"} />)}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>

      <div className="nx-card overflow-x-auto">
        <table className="w-full text-[0.86rem] nx-table" data-testid="visitor-table">
          <thead>
            <tr>
              <th className="px-4 py-3 text-left">Tarih</th>
              <th className="px-4 py-3 text-right w-40">Ziyaretçi Sayısı</th>
              <th className="px-4 py-3 text-right">Cash Count Result</th>
              <th className="px-4 py-3 text-right">Kişi Başı</th>
              <th className="px-4 py-3 text-center w-24">Durum</th>
            </tr>
          </thead>
          <tbody>
            {rows.filter((r) => !q.trim() || r.date.includes(q.trim())).map((r) => {
              const ref = r.count ? refFor(r.date) : null;
              const anomaly = anomalyOf(r.count, ref);
              return (
              <tr key={r.date} className={`border-t border-slate-200 ${anomaly ? "bg-amber-50" : "hover:bg-amber-50/40"}`} data-testid={`visitor-row-${r.date}`}>
                <td className="px-3 py-1 font-mono">
                  <span className="inline-flex items-center gap-1.5">
                    {r.date}
                    {anomaly && (
                      <span title={anomalyText(r.date, r.count, anomaly, ref)} data-testid={`visitor-anomaly-${r.date}`}>
                        <AlertTriangle className="w-4 h-4 text-amber-600" />
                      </span>
                    )}
                  </span>
                </td>
                <td className="px-2 py-0.5">
                  <Input key={`${r.date}-${r.count}`} type="number" min="0" defaultValue={r.count || ""} placeholder="—"
                    className={`h-7 text-right tabular-nums text-xs ${anomaly ? "border-amber-500 ring-1 ring-amber-400" : ""}`} data-testid={`visitor-input-${r.date}`}
                    onBlur={(e) => save(r.date, e.target.value)}
                    onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()} />
                </td>
                <td className={`px-3 py-1 text-right tabular-nums ${r.result < 0 ? "text-rose-600" : ""}`}>{r.result === undefined ? "—" : `$${money(r.result)}`}</td>
                <td className={`px-3 py-1 text-right tabular-nums font-semibold ${r.avg === null ? "text-slate-400" : r.avg < 0 ? "text-rose-600" : "text-emerald-700"}`} data-testid={`visitor-avg-${r.date}`}>
                  {r.avg === null ? "—" : avgText(r.avg)}
                </td>
                <td className="px-3 py-1 text-center">
                  {r.avg === null ? "" : r.avg >= 0
                    ? <span className="nx-badge nx-badge-success">Kazanç</span>
                    : <span className="nx-badge nx-badge-danger">Kayıp</span>}
                </td>
              </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function YearlyView({ lookups, initialYear, onPickMonth }) {
  const [year, setYear] = useState(initialYear);
  const [years, setYears] = useState([initialYear]);
  const [months, setMonths] = useState(null);

  useEffect(() => {
    const cy = currentMonth().slice(0, 4);
    api.get("/cashcounts/months")
      .then((r) => setYears([...new Set([cy, initialYear, ...(r.data || []).map((x) => x.month.slice(0, 4))])].sort().reverse()))
      .catch(() => setYears([...new Set([cy, initialYear])]));
  }, [initialYear]);

  useEffect(() => {
    let cancelled = false;
    setMonths(null);
    const keys = TR_MONTHS.map((_, i) => `${year}-${String(i + 1).padStart(2, "0")}`);
    Promise.all(keys.map(fetchMonth))
      .then((data) => { if (!cancelled) setMonths(keys.map((k, i) => ({ month: k, ...data[i] }))); })
      .catch(() => { if (!cancelled) { setMonths([]); toast.error("Veri yüklenemedi"); } });
    return () => { cancelled = true; };
  }, [year]);

  const stats = useMemo(() => {
    if (!months || !lookups) return null;
    return months.map((m, i) => ({ month: m.month, name: TR_MONTHS[i], ...summarize(buildRows(m.month, m.cash, m.visitors, lookups)) }));
  }, [months, lookups]);

  const total = useMemo(() => {
    if (!stats) return null;
    const filled = stats.filter((s) => s.hasData);
    const fv = filled.reduce((a, s) => a + s.filledVisitors, 0);
    const result = filled.reduce((a, s) => a + s.result, 0);
    return { visitors: stats.reduce((a, s) => a + s.visitors, 0), result, avg: fv ? result / fv : 0, hasData: fv > 0 };
  }, [stats]);

  return (
    <div className="space-y-5" data-testid="visitor-yearly">
      <div className="flex items-center justify-end gap-2">
        <Calendar className="w-4 h-4 text-slate-400" />
        <Select value={year} onValueChange={setYear}>
          <SelectTrigger className="w-28 bg-white" data-testid="visitor-year-select"><SelectValue /></SelectTrigger>
          <SelectContent>{years.map((y) => <SelectItem key={y} value={y}>{y}</SelectItem>)}</SelectContent>
        </Select>
      </div>

      {!stats ? (
        <div className="text-slate-500 text-sm py-10 text-center" data-testid="visitor-yearly-loading">Yükleniyor…</div>
      ) : (
        <>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <Summary label={`${year} Toplam Ziyaretçi`} value={money(total.visitors)} testid="visitor-year-total" />
            <Summary label={`${year} Toplam Result`} value={`$${money(total.result)}`} neg={total.result < 0} testid="visitor-year-result" />
            <Summary label="Yıllık Kişi Başı Ortalama" value={total.hasData ? avgText(total.avg) : "—"} neg={total.avg < 0} testid="visitor-year-avg" />
          </div>

          <div className="nx-card p-5" data-testid="visitor-year-chart">
            <div className="text-[0.72rem] font-semibold uppercase tracking-[0.14em] text-slate-500 mb-3">{year} · Aylık Kişi Başı Ortalama ($)</div>
            <ResponsiveContainer width="100%" height={260}>
              <BarChart data={stats.map((s) => ({ name: s.name.slice(0, 3), full: s.name, avg: s.hasData ? s.avg : 0, hasData: s.hasData }))}>
                <XAxis dataKey="name" {...AXIS} />
                <YAxis {...AXIS} width={64} />
                <Tooltip
                  formatter={(v, _n, p) => (p.payload.hasData ? avgText(v) : "Veri yok")}
                  labelFormatter={(_l, p) => (p && p[0] ? `${p[0].payload.full} ${year}` : "")} {...CHART_TOOLTIP} />
                <ReferenceLine y={0} stroke="rgb(var(--nx-border-strong))" />
                <Bar dataKey="avg" radius={[4, 4, 0, 0]}>
                  {stats.map((s) => <Cell key={s.month} fill={!s.hasData ? "rgb(var(--nx-border-strong))" : s.avg >= 0 ? "rgb(var(--c-emerald-500))" : "rgb(var(--c-rose-500))"} />)}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>

          <div className="nx-card overflow-x-auto">
            <table className="w-full text-[0.86rem] nx-table" data-testid="visitor-year-table">
              <thead>
                <tr>
                  <th className="px-3 py-2 text-left">Ay</th>
                  <th className="px-3 py-2 text-right">Ziyaretçi</th>
                  <th className="px-3 py-2 text-right">Cash Count Result</th>
                  <th className="px-3 py-2 text-right">Kişi Başı</th>
                </tr>
              </thead>
              <tbody>
                {stats.map((s) => (
                  <tr key={s.month} onClick={() => onPickMonth(s.month)} title="Ayın detayını aç"
                    className="border-t border-slate-200 hover:bg-amber-50/60 cursor-pointer" data-testid={`visitor-year-row-${s.month}`}>
                    <td className="px-3 py-1.5 font-medium">{s.name}</td>
                    <td className="px-3 py-1.5 text-right tabular-nums">{s.visitors ? money(s.visitors) : "—"}</td>
                    <td className={`px-3 py-1.5 text-right tabular-nums ${s.result < 0 ? "text-rose-600" : ""}`}>{s.hasData ? `$${money(s.result)}` : "—"}</td>
                    <td className={`px-3 py-1.5 text-right tabular-nums font-semibold ${!s.hasData ? "text-slate-400" : s.avg < 0 ? "text-rose-600" : "text-emerald-700"}`}>
                      {s.hasData ? avgText(s.avg) : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}

function Summary({ label, value, neg, testid }) {
  return (
    <div className="nx-card px-5 py-4">
      <div className="text-[0.68rem] uppercase tracking-[0.14em] text-slate-500 font-semibold">{label}</div>
      <div className={`text-[1.6rem] font-bold nx-num mt-1 ${neg ? "text-rose-600" : "text-slate-900"}`} data-testid={testid}>{value}</div>
    </div>
  );
}

function Compare({ cur, prev }) {
  const diff = cur.avg - prev.avg;
  const up = diff >= 0;
  return (
    <div className="nx-card px-5 py-4" data-testid="visitor-compare">
      <div className="text-[0.68rem] uppercase tracking-[0.14em] text-slate-500 font-semibold">Geçen Ay ile Karşılaştırma</div>
      <div className="flex items-baseline justify-between mt-1 text-sm tabular-nums">
        <span>Bu ay <b className={cur.avg < 0 ? "text-rose-600" : ""}>{cur.hasData ? avgText(cur.avg) : "—"}</b></span>
        <span className="text-slate-500">Geçen ay <b className={prev.avg < 0 ? "text-rose-600" : ""} data-testid="visitor-prev-avg">{prev.hasData ? avgText(prev.avg) : "—"}</b></span>
      </div>
      {prev.hasData && cur.hasData && (
        <div className={`text-sm font-semibold mt-1 flex items-center gap-1 ${up ? "text-emerald-700" : "text-rose-600"}`} data-testid="visitor-compare-diff">
          {up ? <ArrowUpRight className="w-4 h-4" /> : <ArrowDownRight className="w-4 h-4" />} {avgText(diff)} kişi başı
        </div>
      )}
    </div>
  );
}
