import { useEffect, useState } from "react";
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

export default function TipCount() {
  const [rows, setRows] = useState([]);
  const [month, setMonth] = useState(currentMonth());
  const [downloading, setDownloading] = useState(false);
  const navigate = useNavigate();
  const { user } = useAuth();
  const isAdmin = user?.role === "admin";

  const load = (m) => {
    if (!m) return;
    api.get(`/tipcounts?month=${m}`).then((r) => setRows(r.data)).catch(() => setRows([]));
  };
  useEffect(() => { load(month); }, [month]);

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
    if (!window.confirm("Delete?")) return;
    await api.delete(`/tipcounts/${id}`);
    toast.success("Deleted");
    load(month);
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
      <div className="flex items-end justify-between">
        <div>
          <div className="text-xs uppercase tracking-[0.18em] text-amber-600">Operations</div>
          <h1 className="text-3xl font-semibold flex items-center gap-2">
            <Coins className="w-7 h-7" /> Tip Count
          </h1>
          <p className="text-sm text-slate-500 mt-1">Tip totals per game and box</p>
        </div>
        <Button
          data-testid={TID.newTipBtn}
          onClick={() => navigate("/tip-count/new")}
          className="bg-slate-900 text-white hover:bg-slate-800"
        >
          <Plus className="w-4 h-4 mr-2" /> New Tip Count
        </Button>
      </div>

      <MonthTabs endpoint="/tipcounts/months" value={month} onChange={setMonth} />

      <div className="flex justify-end">
        <Button
          variant="outline"
          size="sm"
          onClick={downloadMonthly}
          disabled={downloading || rows.length === 0}
          data-testid="tipcounts-monthly-download"
        >
          <Download className="w-4 h-4 mr-2" />
          {downloading ? "İndiriliyor…" : "Aylık Raporu İndir"}
        </Button>
      </div>

      <div className="grid grid-cols-3 gap-3">
        <TipStat label="Aylık Toplam ($)" value={`$${monthTotal.toLocaleString("tr-TR", { maximumFractionDigits: 0 })}`} accent="emerald" />
        <TipStat label="Kayıt Sayısı" value={rows.length} />
        <TipStat label="Günlük Ortalama ($)" value={`$${avgPerDay.toLocaleString("tr-TR", { maximumFractionDigits: 0 })}`} accent="amber" />
      </div>

      <Card className="border-slate-200">
        <CardContent className="p-0">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-slate-600 text-xs uppercase">
              <tr>
                <th className="px-4 py-3 text-left">Date</th>
                <th className="px-4 py-3 text-right">Grand Total ($)</th>
                <th className="px-4 py-3 text-left">By</th>
                <th className="px-4 py-3"></th>
              </tr>
            </thead>
            <tbody>
              {rows.length === 0 && (
                <tr><td colSpan="4" className="text-center py-12 text-slate-400">Bu ay için kayıt yok.</td></tr>
              )}
              {rows.map((r) => (
                <tr
                  key={r.id}
                  onClick={() => navigate(`/tip-count/${r.id}`)}
                  className="border-t border-slate-100 hover:bg-amber-50/40 cursor-pointer"
                >
                  <td className="px-4 py-3 font-medium">{r.date}</td>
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
