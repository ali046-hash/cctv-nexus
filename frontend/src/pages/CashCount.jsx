import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import StatCard, { STAT_ICONS } from "@/components/StatCard";
import api from "@/lib/api";
import { useAuth } from "@/contexts/AuthContext";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Plus, Trash2, Wallet, Download } from "lucide-react";
import { toast } from "sonner";
import { TID } from "@/constants/testIds";
import MonthTabs, { currentMonth } from "@/components/MonthTabs";
import PageHeader from "@/components/PageHeader";
import ReportActions from "@/components/ReportActions";
import { DateRange, SearchBox, filterParams, highlight, useDebounced } from "@/components/ListFilters";

export default function CashCount() {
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
    api.get(`/cashcounts?${p.toString()}`).then((r) => setRows(r.data)).catch(() => setRows([]));
  }, [dq, range.from, range.to, rangeOn, month]);
  useEffect(() => { load(); }, [load]);

  const del = async (id) => {
    if (!window.confirm("Bu Cash Count silinsin mi?")) return;
    await api.delete(`/cashcounts/${id}`);
    toast.success("Silindi");
    load();
  };

  const downloadMonthly = async () => {
    if (!month) return;
    setDownloading(true);
    try {
      const r = await api.get(`/cashcounts/monthly-excel?month=${month}`, { responseType: "blob" });
      const url = URL.createObjectURL(r.data);
      const a = document.createElement("a");
      a.href = url;
      a.download = `cashcount_${month}.pdf`;
      a.click();
      URL.revokeObjectURL(url);
      toast.success(`${month} raporu indirildi`);
    } catch (e) {
      toast.error("İndirme başarısız");
    } finally {
      setDownloading(false);
    }
  };

  const compute = (s) => {
    let f = 0, c = 0, d = 0;
    (s.games || []).forEach((g) => { f += Number(g.fill || 0); c += Number(g.credit || 0); d += Number(g.drop || 0); });
    return { f, c, d, result: c + d - f };
  };

  const totals = rows.reduce(
    (acc, r) => {
      const t = compute(r);
      acc.fill += t.f;
      acc.credit += t.c;
      acc.drop += t.d;
      acc.result += t.result;
      acc.slotDrop += Number(r.slot_drop || 0);
      acc.slotResult += Number(r.slot_result || 0);
      return acc;
    },
    { fill: 0, credit: 0, drop: 0, result: 0, slotDrop: 0, slotResult: 0 }
  );
  const totalCasino = totals.result + totals.slotResult + rows.reduce((a, r) => a + Number(r.cash_game_result || 0), 0);

  return (
    <div className="space-y-6">
      <PageHeader
        icon={Wallet}
        eyebrow="Operations · Kasa sayımı"
        title="Cash Count"
        description="Fill · Credit · Drop · Result · Hold"
        filters={<>
          <SearchBox value={q} onChange={setQ} placeholder="Ara: tarih, not, kaydeden…" testId="cash-search" />
          <DateRange from={range.from} to={range.to} onChange={setRange} testId="cash-dates" />
        </>}
        actions={<>
          <ReportActions kind="cashcounts" title="Cash Count Kayıtları" filters={{ q: dq, ...range }} extra={rangeOn ? {} : { month }} />
          {!rangeOn && (
            <Button variant="outline" size="sm" onClick={downloadMonthly} disabled={downloading || rows.length === 0} data-testid="cashcounts-monthly-download">
              <Download className="w-4 h-4 mr-2" /> {downloading ? "İndiriliyor…" : "Aylık rapor"}
            </Button>
          )}
          <Button data-testid={TID.newCashBtn} onClick={() => navigate("/cash-count/new")} className="bg-slate-900 text-white hover:bg-slate-800">
            <Plus className="w-4 h-4 mr-2" /> New Cash Count
          </Button>
        </>}
      />

      {rangeOn
        ? <span className="nx-badge nx-badge-gold" data-testid="range-active">Tarih aralığı: {range.from || "…"} – {range.to || "…"}</span>
        : <MonthTabs endpoint="/cashcounts/months" value={month} onChange={setMonth} />}

      {/* Month summary */}
      <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3">
        <CashStat label="Aylık Fill" value={totals.fill} />
        <CashStat label="Aylık Credit" value={totals.credit} />
        <CashStat label="Aylık LG Drop" value={totals.drop} accent="amber" />
        <CashStat label="Aylık LG Result" value={totals.result} accent={totals.result >= 0 ? "emerald" : "red"} />
        <CashStat label="Aylık Slot Drop" value={totals.slotDrop} accent="slot" />
        <CashStat label="Aylık Slot Result" value={totals.slotResult} accent={totals.slotResult >= 0 ? "emerald" : "red"} />
      </div>
      <div className="nx-card border-2 !border-amber-500/60 px-7 py-5 grid grid-cols-3 items-center gap-4"
           style={{ background: "linear-gradient(120deg, rgb(var(--nx-gold) / 0.12), rgb(var(--nx-surface)) 55%)" }}>
        <div>
          <div className="nx-eyebrow">Toplam Casino Result</div>
          <div className="text-[0.86rem] text-slate-600 mt-1">{rangeOn ? `${range.from || "…"} – ${range.to || "…"}` : month}</div>
        </div>
        <div className="text-center border-l border-r border-amber-500/30 px-4">
          <div className="text-[0.68rem] uppercase tracking-[0.18em] font-semibold text-slate-500">Toplam Drop (LG + Slot)</div>
          <div className="text-[1.9rem] font-bold nx-num text-slate-900" data-testid="monthly-total-drop">
            ${(totals.drop + totals.slotDrop).toLocaleString("tr-TR", { maximumFractionDigits: 0 })}
          </div>
        </div>
        <div className="text-right pl-4">
          <div className="text-[0.68rem] uppercase tracking-[0.18em] font-semibold text-slate-500" data-testid="monthly-total-casino-label">Toplam Result (LG + Slot Result)</div>
          <div className={`text-[1.9rem] font-bold nx-num ${totalCasino < 0 ? "text-rose-600" : "text-amber-600"}`} data-testid="monthly-total-casino">
            ${totalCasino.toLocaleString("tr-TR", { maximumFractionDigits: 0 })}
          </div>
        </div>
      </div>

      <Card className="overflow-hidden">
        <CardContent className="p-0">
          <table className="w-full text-[0.86rem] nx-table">
            <thead>
              <tr>
                <th className="px-4 py-3 text-left">Date</th>
                <th className="px-4 py-3 text-right">Total Fill</th>
                <th className="px-4 py-3 text-right">Total Credit</th>
                <th className="px-4 py-3 text-right">LG Drop</th>
                <th className="px-4 py-3 text-right">LG Result</th>
                <th className="px-4 py-3 text-right">Slot Drop</th>
                <th className="px-4 py-3 text-right">Slot Result</th>
                <th className="px-4 py-3 text-left">By</th>
                <th className="px-4 py-3"></th>
              </tr>
            </thead>
            <tbody>
              {rows.length === 0 && (
                <tr><td colSpan="9" className="text-center py-16 text-slate-500">{rangeOn || dq ? "Bu filtrelerle kayıt bulunamadı." : "Bu ay için kayıt yok."}</td></tr>
              )}
              {rows.map((r) => {
                const t = compute(r);
                const money = (v) => `$${Number(v || 0).toLocaleString("tr-TR", { maximumFractionDigits: 0 })}`;
                const slotR = Number(r.slot_result || 0);
                return (
                  <tr
                    key={r.id}
                    onClick={() => navigate(`/cash-count/${r.id}`)}
                    className="border-t border-slate-100 hover:bg-amber-50/40 cursor-pointer"
                  >
                    <td className="px-4 py-3 font-semibold text-slate-900 nx-num">{highlight(r.date, dq)}</td>
                    <td className="px-4 py-3 text-right tabular-nums">{money(t.f)}</td>
                    <td className="px-4 py-3 text-right tabular-nums">{money(t.c)}</td>
                    <td className="px-4 py-3 text-right tabular-nums">{money(t.d)}</td>
                    <td className={`px-4 py-3 text-right tabular-nums font-semibold ${t.result < 0 ? "text-rose-600" : ""}`}>{money(t.result)}</td>
                    <td className="px-4 py-3 text-right tabular-nums">{money(r.slot_drop)}</td>
                    <td className={`px-4 py-3 text-right tabular-nums font-semibold ${slotR < 0 ? "text-rose-600" : ""}`}>{money(slotR)}</td>
                    <td className="px-4 py-3 text-xs text-slate-500">{r.created_by}</td>
                    <td className="px-4 py-3 text-right">
                      {isAdmin && (
<button data-testid={`cash-delete-${r.id}`} onClick={(e) => { e.stopPropagation(); del(r.id); }} className="text-slate-400 hover:text-red-600">
                        <Trash2 className="w-4 h-4" />
                      </button>
)}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </CardContent>
      </Card>
    </div>
  );
}

function CashStat({ label, value, accent }) {
  const v = Number(value || 0);
  const tint = { emerald: "emerald", red: "red", amber: "amber", slot: "indigo" }[accent] || "blue";
  const icon = accent === "red" ? STAT_ICONS.TrendingDown : accent === "emerald" ? STAT_ICONS.TrendingUp
    : accent === "slot" ? STAT_ICONS.Dices : accent === "amber" ? STAT_ICONS.Coins : STAT_ICONS.Wallet;
  return (
    <StatCard label={label} tint={tint} icon={icon} testId={`stat-${label}`}
      value={`$${v.toLocaleString("tr-TR", { maximumFractionDigits: 0 })}`} />
  );
}
