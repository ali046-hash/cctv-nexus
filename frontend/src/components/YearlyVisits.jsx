import { useEffect, useState } from "react";
import { ResponsiveContainer, BarChart, Bar, XAxis, YAxis, Tooltip, Cell, ReferenceLine } from "recharts";
import { fetchMonth, buildRows, summarize, avgText } from "@/pages/VisitorTrend";

const MONTHS = ["Oca", "Şub", "Mar", "Nis", "May", "Haz", "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara"];

export default function YearlyVisits({ year, lookups }) {
  const [data, setData] = useState(null);

  useEffect(() => {
    if (!lookups) return;
    setData(null);
    const months = MONTHS.map((_, i) => `${year}-${String(i + 1).padStart(2, "0")}`);
    Promise.all(months.map((m) => fetchMonth(m).then((d) => summarize(buildRows(m, d.cash, d.visitors, lookups)))))
      .then((sums) => setData(sums.map((s, i) => ({ name: MONTHS[i], ...s, avg: s.hasData ? s.avg : null }))));
  }, [year, lookups]);

  if (!data) return <div className="text-sm text-slate-500 py-10 text-center" data-testid="yearly-loading">Yükleniyor…</div>;

  return (
    <div className="space-y-4" data-testid="yearly-visits">
      <div className="border-2 border-slate-900 bg-white p-3" data-testid="yearly-chart">
        <div className="text-xs font-semibold uppercase tracking-wider text-slate-600 mb-2">{year} — Aylık Kişi Başı Ortalama ($)</div>
        <ResponsiveContainer width="100%" height={220}>
          <BarChart data={data.map((d) => ({ ...d, v: d.avg ?? 0 }))}>
            <XAxis dataKey="name" tick={{ fontSize: 11 }} />
            <YAxis tick={{ fontSize: 10 }} width={55} />
            <Tooltip formatter={(v) => avgText(v)} />
            <ReferenceLine y={0} stroke="#64748b" />
            <Bar dataKey="v">{data.map((d) => <Cell key={d.name} fill={(d.avg ?? 0) >= 0 ? "#10b981" : "#f43f5e"} />)}</Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
      <div className="border-2 border-slate-900 bg-white overflow-x-auto">
        <table className="w-full text-sm nx-head" data-testid="yearly-table">
          <thead className="bg-slate-900 text-amber-400 text-xs">
            <tr>
              <th className="px-3 py-2 text-left">Ay</th>
              <th className="px-3 py-2 text-right">Ziyaretçi</th>
              <th className="px-3 py-2 text-right">Result</th>
              <th className="px-3 py-2 text-right">Kişi Başı</th>
            </tr>
          </thead>
          <tbody>
            {data.map((d) => (
              <tr key={d.name} className="border-t border-slate-200" data-testid={`yearly-row-${d.name}`}>
                <td className="px-3 py-1">{d.name}</td>
                <td className="px-3 py-1 text-right tabular-nums">{d.visitors ? d.visitors.toLocaleString("tr-TR") : "—"}</td>
                <td className={`px-3 py-1 text-right tabular-nums ${d.result < 0 ? "text-rose-600" : ""}`}>{d.hasData ? `$${Math.round(d.result).toLocaleString("tr-TR")}` : "—"}</td>
                <td className={`px-3 py-1 text-right tabular-nums font-semibold ${d.avg === null ? "text-slate-400" : d.avg < 0 ? "text-rose-600" : "text-emerald-700"}`}>{d.avg === null ? "—" : avgText(d.avg)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
