import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import api from "@/lib/api";
import { useAuth } from "@/contexts/AuthContext";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import StatCard, { STAT_ICONS } from "@/components/StatCard";
import MonthTabs, { currentMonth } from "@/components/MonthTabs";
import { Plus, Trash2, UserCheck, Search, FileDown } from "lucide-react";
import { toast } from "sonner";
import { DEALER_GAMES, gameAverage, fmtPoint, downloadDealerPdf } from "@/lib/dealerCalc";

export default function DealerEvals() {
  const [rows, setRows] = useState([]);
  const [month, setMonth] = useState(currentMonth());
  const [q, setQ] = useState("");
  const navigate = useNavigate();
  const { user } = useAuth();
  const isAdmin = user?.role === "admin";

  const load = (m) => {
    if (!m) return;
    api.get("/dealer-evals", { params: { month: m } }).then((r) => setRows(r.data)).catch(() => setRows([]));
  };
  useEffect(() => { load(month); }, [month]);

  const del = async (id) => {
    if (!window.confirm("Bu değerlendirme silinsin mi?")) return;
    try {
      await api.delete(`/dealer-evals/${id}`);
      toast.success("Silindi");
      load(month);
    } catch (e) {
      toast.error(e.response?.data?.detail || "Silinemedi");
    }
  };

  const enriched = useMemo(() => rows.map((r) => ({
    ...r,
    avgs: Object.fromEntries(DEALER_GAMES.map((g) => [g.key, gameAverage(r.games?.[g.key])])),
  })), [rows]);

  const filtered = useMemo(() => {
    const s = q.trim().toLocaleLowerCase("tr-TR");
    if (!s) return enriched;
    return enriched.filter((r) => `${r.dealer} ${r.evaluator}`.toLocaleLowerCase("tr-TR").includes(s));
  }, [enriched, q]);

  const dealerCount = new Set(rows.map((r) => (r.dealer || "").toLocaleLowerCase("tr-TR")).filter(Boolean)).size;

  return (
    <div className="space-y-6" data-testid="dealer-evals-page">
      <div className="flex items-end justify-between flex-wrap gap-3">
        <div>
          <div className="text-xs uppercase tracking-[0.18em] text-amber-600">Operations</div>
          <h1 className="text-3xl font-semibold flex items-center gap-2"><UserCheck className="w-7 h-7" /> Dealer Değerlendirme</h1>
          <p className="text-sm text-slate-500 mt-1">BlackJack · Card Game · Roulette performans puanları</p>
        </div>
        <Button data-testid="dealer-new" onClick={() => navigate("/dealer-eval/new")} className="bg-slate-900 text-white hover:bg-slate-800">
          <Plus className="w-4 h-4 mr-2" /> Yeni Değerlendirme
        </Button>
      </div>

      <div className="flex items-center justify-between gap-3 flex-wrap">
        <MonthTabs endpoint="/dealer-evals/months" value={month} onChange={setMonth} />
        <div className="relative">
          <Search className="w-4 h-4 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
          <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Dealer / değerlendiren ara…" className="pl-8 w-64 bg-white" data-testid="dealer-search" />
        </div>
      </div>

      <div className="grid grid-cols-2 gap-3">
        <StatCard label="Değerlendirme Sayısı" value={rows.length} tint="blue" icon={STAT_ICONS.Hash} testId="stat-dealer-count" />
        <StatCard label="Değerlendirilen Dealer" value={dealerCount} tint="amber" icon={STAT_ICONS.CalendarDays} testId="stat-dealer-unique" />
      </div>

      <Card className="border-slate-200">
        <CardContent className="p-0 overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-slate-600 text-xs uppercase">
              <tr>
                <th className="px-4 py-3 text-left">Tarih</th>
                <th className="px-4 py-3 text-left">Dealer</th>
                <th className="px-4 py-3 text-left">Değerlendiren</th>
                {DEALER_GAMES.map((g) => <th key={g.key} className="px-4 py-3 text-right">{g.name} Point</th>)}
                <th className="px-4 py-3 text-left">Kaydeden</th>
                <th className="px-4 py-3"></th>
              </tr>
            </thead>
            <tbody>
              {filtered.length === 0 && (
                <tr><td colSpan={6 + DEALER_GAMES.length} className="text-center py-12 text-slate-400">Bu ay için kayıt yok.</td></tr>
              )}
              {filtered.map((r) => (
                <tr key={r.id} onClick={() => navigate(`/dealer-eval/${r.id}`)}
                  className="border-t border-slate-100 hover:bg-amber-50/40 cursor-pointer" data-testid={`dealer-row-${r.id}`}>
                  <td className="px-4 py-3 font-medium">{r.date}</td>
                  <td className="px-4 py-3 font-semibold">{r.dealer}</td>
                  <td className="px-4 py-3 text-slate-600">{r.evaluator || "—"}</td>
                  {DEALER_GAMES.map((g) => (
                    <td key={g.key} className="px-4 py-3 text-right tabular-nums">
                      {r.avgs[g.key] === null ? <span className="text-slate-300">—</span> : fmtPoint(r.avgs[g.key])}
                    </td>
                  ))}
                  <td className="px-4 py-3 text-xs text-slate-500">{r.created_by}</td>
                  <td className="px-4 py-3 text-right whitespace-nowrap">
                    <button data-testid={`dealer-pdf-${r.id}`} title="PDF indir"
                      onClick={(e) => { e.stopPropagation(); downloadDealerPdf(r.id, r.dealer, r.date).catch(() => toast.error("PDF oluşturulamadı")); }}
                      className="text-slate-400 hover:text-slate-900 mr-3">
                      <FileDown className="w-4 h-4" />
                    </button>
                    {isAdmin && (
                      <button data-testid={`dealer-delete-${r.id}`} onClick={(e) => { e.stopPropagation(); del(r.id); }} className="text-slate-400 hover:text-red-600">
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
