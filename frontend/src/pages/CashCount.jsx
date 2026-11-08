import { useEffect, useState } from "react";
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

export default function CashCount() {
  const [rows, setRows] = useState([]);
  const [month, setMonth] = useState(currentMonth());
  const [downloading, setDownloading] = useState(false);
  const navigate = useNavigate();
  const { user } = useAuth();
  const isAdmin = user?.role === "admin";

  const load = (m) => {
    if (!m) return;
    api.get(`/cashcounts?month=${m}`).then((r) => setRows(r.data)).catch(() => setRows([]));
  };
  useEffect(() => { load(month); }, [month]);

  const del = async (id) => {
    if (!window.confirm("Delete?")) return;
    await api.delete(`/cashcounts/${id}`);
    toast.success("Deleted");
    load(month);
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
      <div className="flex items-end justify-between">
        <div>
          <div className="text-xs uppercase tracking-[0.18em] text-amber-600">Operations</div>
          <h1 className="text-3xl font-semibold flex items-center gap-2">
            <Wallet className="w-7 h-7" /> Cash Count
          </h1>
          <p className="text-sm text-slate-500 mt-1">Fill · Credit · Drop · Result · Hold</p>
        </div>
        <Button
          data-testid={TID.newCashBtn}
          onClick={() => navigate("/cash-count/new")}
          className="bg-slate-900 text-white hover:bg-slate-800"
        >
          <Plus className="w-4 h-4 mr-2" /> New Cash Count
        </Button>
      </div>

      <MonthTabs endpoint="/cashcounts/months" value={month} onChange={setMonth} />

      <div className="flex justify-end">
        <Button
          variant="outline"
          size="sm"
          onClick={downloadMonthly}
          disabled={downloading || rows.length === 0}
          data-testid="cashcounts-monthly-download"
        >
          <Download className="w-4 h-4 mr-2" />
          {downloading ? "İndiriliyor…" : "Aylık Raporu İndir"}
        </Button>
      </div>

      {/* Month summary */}
      <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3">
        <CashStat label="Aylık Fill" value={totals.fill} />
        <CashStat label="Aylık Credit" value={totals.credit} />
        <CashStat label="Aylık LG Drop" value={totals.drop} accent="amber" />
        <CashStat label="Aylık LG Result" value={totals.result} accent={totals.result >= 0 ? "emerald" : "red"} />
        <CashStat label="Aylık Slot Drop" value={totals.slotDrop} accent="slot" />
        <CashStat label="Aylık Slot Result" value={totals.slotResult} accent={totals.slotResult >= 0 ? "emerald" : "red"} />
      </div>
      <div className="grid">
        <div className="night-keep rounded-lg border-2 border-amber-400 bg-gradient-to-br from-slate-900 to-slate-800 text-amber-300 px-6 py-4 grid grid-cols-3 items-center gap-4">
          <div className="text-sm uppercase tracking-[0.22em] font-semibold">Toplam Casino Result ({month})</div>
          <div className="text-center border-l border-r border-amber-400/40 px-4">
            <div className="text-xs uppercase tracking-[0.22em] font-semibold text-amber-200">Toplam Drop (LG + Slot)</div>
            <div className="text-3xl font-bold tabular-nums" data-testid="monthly-total-drop">
              ${(totals.drop + totals.slotDrop).toLocaleString("tr-TR", { maximumFractionDigits: 0 })}
            </div>
          </div>
          <div className={`text-right pl-4 ${totalCasino < 0 ? "text-rose-400" : ""}`}>
            <div className="text-xs uppercase tracking-[0.22em] font-semibold text-amber-200" data-testid="monthly-total-casino-label">Toplam Result (LG + Slot Result)</div>
            <div className="text-3xl font-bold tabular-nums" data-testid="monthly-total-casino">
            ${totalCasino.toLocaleString("tr-TR", { maximumFractionDigits: 0 })}
            </div>
          </div>
        </div>
      </div>

      <Card className="border-slate-200">
        <CardContent className="p-0">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-slate-600 uppercase text-xs tracking-wider">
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
                <tr><td colSpan="9" className="text-center py-12 text-slate-400">Bu ay için kayıt yok.</td></tr>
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
                    <td className="px-4 py-3 font-medium">{r.date}</td>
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
