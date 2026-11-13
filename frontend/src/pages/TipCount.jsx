import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import StatCard, { STAT_ICONS } from "@/components/StatCard";
import api from "@/lib/api";
import { useAuth } from "@/contexts/AuthContext";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Plus, Trash2, Coins, Download } from "lucide-react";
import { toast } from "sonner";
import { TID } from "@/constants/testIds";
import MonthTabs, { currentMonth } from "@/components/MonthTabs";
import PageHeader from "@/components/PageHeader";
import ReportActions from "@/components/ReportActions";
import { DateRange, SearchBox, filterParams, highlight, useDebounced } from "@/components/ListFilters";

export default function TipCount() {
  const [rows, setRows] = useState([]);
  const [month, setMonth] = useState(currentMonth());
  const [downloading, setDownloading] = useState(false);
  const [q, setQ] = useState("");
  const [range, setRange] = useState({ from: "", to: "" });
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
    api.get(`/tipcounts?${p.toString()}`).then((r) => setRows(r.data)).catch(() => setRows([]));
  }, [dq, range.from, range.to, rangeOn, month]);
  useEffect(() => { load(); }, [load]);

  const grand = (s) => {
    const r = s.rates || {};
    let total = 0;
    (s.items || []).forEach((it) => {
      let v = Number(it.usd || 0) + Number(it.chip || 0);
      v += Number(it.eur || 0) * Number(r.eur || 0);
      v += r.try ? Number(it.try || 0) / Number(r.try) : 0;
      v += Number(it.gbp || 0) * Number(r.gbp || 0);
      total += Math.round(v + 1e-9);
    });
    return total;
  };

  const del = async (id) => {
    if (!window.confirm("Bu Tip Count silinsin mi?")) return;
    await api.delete(`/tipcounts/${id}`);
    toast.success("Silindi");
    load();
  };

  const downloadMonthly = async () => {
    if (!month) return;
    setDownloading(true);
    try {
      const r = await api.get(`/tipcounts/monthly-excel?month=${month}`, { responseType: "blob" });
      const url = URL.createObjectURL(r.data);
      const a = document.createElement("a");
      a.href = url;
      a.download = `tipcount_${month}.pdf`;
      a.click();
      URL.revokeObjectURL(url);
      toast.success(`${month} raporu indirildi`);
    } catch (e) {
      toast.error("İndirme başarısız");
    } finally {
      setDownloading(false);
    }
  };

  const monthTotal = rows.reduce((acc, r) => acc + grand(r), 0);
  const avgPerDay = rows.length ? monthTotal / rows.length : 0;

  return (
    <div className="space-y-6">
      <PageHeader
        icon={Coins}
        eyebrow="Operations · Bahşiş sayımı"
        title="Tip Count"
        description="Oyun ve kutu bazında bahşiş toplamları"
        filters={<>
          <SearchBox value={q} onChange={setQ} placeholder="Ara: tarih, isim, not…" testId="tip-search" />
          <DateRange from={range.from} to={range.to} onChange={setRange} testId="tip-dates" />
        </>}
        actions={<>
          <ReportActions kind="tipcounts" title="Tip Count Kayıtları" filters={{ q: dq, ...range }} extra={rangeOn ? {} : { month }} />
          {!rangeOn && (
            <Button variant="outline" size="sm" onClick={downloadMonthly} disabled={downloading || rows.length === 0} data-testid="tipcounts-monthly-download">
              <Download className="w-4 h-4 mr-2" /> {downloading ? "İndiriliyor…" : "Aylık rapor"}
            </Button>
          )}
          <Button data-testid={TID.newTipBtn} onClick={() => navigate("/tip-count/new")} className="bg-slate-900 text-white hover:bg-slate-800">
            <Plus className="w-4 h-4 mr-2" /> New Tip Count
          </Button>
        </>}
      />

      {rangeOn
        ? <span className="nx-badge nx-badge-gold" data-testid="range-active">Tarih aralığı: {range.from || "…"} – {range.to || "…"}</span>
        : <MonthTabs endpoint="/tipcounts/months" value={month} onChange={setMonth} />}

      <div className="grid grid-cols-3 gap-4">
        <TipStat label="Aylık Toplam ($)" value={`$${monthTotal.toLocaleString("tr-TR", { maximumFractionDigits: 0 })}`} accent="emerald" />
        <TipStat label="Kayıt Sayısı" value={rows.length} />
        <TipStat label="Günlük Ortalama ($)" value={`$${avgPerDay.toLocaleString("tr-TR", { maximumFractionDigits: 0 })}`} accent="amber" />
      </div>

      <Card className="overflow-hidden">
        <CardContent className="p-0">
          <table className="w-full text-[0.86rem] nx-table">
            <thead>
              <tr>
                <th className="px-5 py-3.5 text-left">Tarih</th>
                <th className="px-4 py-3.5 text-right">Kişi</th>
                <th className="px-4 py-3.5 text-right">Genel Toplam ($)</th>
                <th className="px-4 py-3.5 text-left">Kaydeden</th>
                <th className="px-4 py-3.5 w-12"></th>
              </tr>
            </thead>
            <tbody>
              {rows.length === 0 && (
                <tr><td colSpan="5" className="text-center py-16 text-slate-500">{rangeOn || dq ? "Bu filtrelerle kayıt bulunamadı." : "Bu ay için kayıt yok."}</td></tr>
              )}
              {rows.map((r) => (
                <tr
                  key={r.id}
                  onClick={() => navigate(`/tip-count/${r.id}`)}
                  className="border-t border-slate-100 hover:bg-amber-50/40 cursor-pointer"
                >
                  <td className="px-5 py-3 font-semibold text-slate-900 nx-num">{highlight(r.date, dq)}</td>
                  <td className="px-4 py-3 text-right nx-num text-slate-600">{(r.items || []).length}</td>
                  <td className="px-4 py-3 text-right tabular-nums font-semibold">
                    ${grand(r).toLocaleString("tr-TR", { maximumFractionDigits: 0 })}
                  </td>
                  <td className="px-4 py-3 text-xs text-slate-500">{r.created_by}</td>
                  <td className="px-4 py-3 text-right">
                    {isAdmin && (
<button data-testid={`tip-delete-${r.id}`} onClick={(e) => { e.stopPropagation(); del(r.id); }} className="text-slate-400 hover:text-red-600">
                      <Trash2 className="w-4 h-4" />
                    </button>
)}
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

function TipStat({ label, value, accent }) {
  const tint = { emerald: "emerald", amber: "amber" }[accent] || "blue";
  const icon = accent === "emerald" ? STAT_ICONS.Coins : accent === "amber" ? STAT_ICONS.CalendarDays : STAT_ICONS.Hash;
  return <StatCard label={label} value={value} tint={tint} icon={icon} testId={`stat-${label}`} />;
}
