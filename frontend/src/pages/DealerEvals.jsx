import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import api from "@/lib/api";
import { useAuth } from "@/contexts/AuthContext";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import StatCard, { STAT_ICONS } from "@/components/StatCard";
import MonthTabs, { currentMonth } from "@/components/MonthTabs";
import { Plus, Trash2, UserCheck, FileDown } from "lucide-react";
import { toast } from "sonner";
import { DEALER_GAMES, gameAverage, fmtPoint, downloadDealerPdf } from "@/lib/dealerCalc";
import PageHeader from "@/components/PageHeader";
import ReportActions from "@/components/ReportActions";
import { DateRange, SearchBox, filterParams, highlight, useDebounced } from "@/components/ListFilters";

export default function DealerEvals() {
  const [rows, setRows] = useState([]);
  const [month, setMonth] = useState(currentMonth());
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
    api.get(`/dealer-evals?${p.toString()}`).then((r) => setRows(r.data)).catch(() => setRows([]));
  }, [dq, range.from, range.to, rangeOn, month]);
  useEffect(() => { load(); }, [load]);

  const del = async (id) => {
    if (!window.confirm("Bu değerlendirme silinsin mi?")) return;
    try {
      await api.delete(`/dealer-evals/${id}`);
      toast.success("Silindi");
      load();
    } catch (e) {
      toast.error(e.response?.data?.detail || "Silinemedi");
    }
  };

  const enriched = useMemo(() => rows.map((r) => ({
    ...r,
    avgs: Object.fromEntries(DEALER_GAMES.map((g) => [g.key, gameAverage(r.games?.[g.key])])),
  })), [rows]);

  const dealerCount = new Set(rows.map((r) => (r.dealer || "").toLocaleLowerCase("tr-TR")).filter(Boolean)).size;

  return (
    <div className="space-y-6" data-testid="dealer-evals-page">
      <PageHeader
        icon={UserCheck}
        eyebrow="Operations · Performans"
        title="Dealer Değerlendirme"
        description="BlackJack · Card Game · Roulette performans puanları"
        filters={<>
          <SearchBox value={q} onChange={setQ} placeholder="Dealer / değerlendiren ara…" testId="dealer-search" />
          <DateRange from={range.from} to={range.to} onChange={setRange} testId="dealer-dates" />
        </>}
        actions={<>
          <ReportActions kind="dealer-evals" title="Dealer Değerlendirme" filters={{ q: dq, ...range }} extra={rangeOn ? {} : { month }} />
          <Button data-testid="dealer-new" onClick={() => navigate("/dealer-eval/new")} className="bg-slate-900 text-white hover:bg-slate-800">
            <Plus className="w-4 h-4 mr-2" /> Yeni Değerlendirme
          </Button>
        </>}
      />

      {rangeOn
        ? <span className="nx-badge nx-badge-gold" data-testid="range-active">Tarih aralığı: {range.from || "…"} – {range.to || "…"}</span>
        : <MonthTabs endpoint="/dealer-evals/months" value={month} onChange={setMonth} />}

      <div className="grid grid-cols-2 gap-4">
        <StatCard label="Değerlendirme sayısı" value={rows.length} tint="blue" icon={STAT_ICONS.Hash} testId="stat-dealer-count" />
        <StatCard label="Değerlendirilen dealer" value={dealerCount} tint="amber" icon={STAT_ICONS.CalendarDays} testId="stat-dealer-unique" />
      </div>

      <Card className="overflow-hidden">
        <CardContent className="p-0 overflow-x-auto">
          <table className="w-full text-[0.86rem] nx-table">
            <thead>
              <tr>
                <th className="px-5 py-3.5 text-left">Tarih</th>
                <th className="px-4 py-3.5 text-left">Dealer</th>
                <th className="px-4 py-3.5 text-left">Değerlendiren</th>
                {DEALER_GAMES.map((g) => <th key={g.key} className="px-4 py-3.5 text-right">{g.name} Point</th>)}
                <th className="px-4 py-3.5 text-left">Kaydeden</th>
                <th className="px-4 py-3.5"></th>
              </tr>
            </thead>
            <tbody>
              {enriched.length === 0 && (
                <tr><td colSpan={6 + DEALER_GAMES.length} className="text-center py-16 text-slate-500">{rangeOn || dq ? "Bu filtrelerle kayıt bulunamadı." : "Bu ay için kayıt yok."}</td></tr>
              )}
              {enriched.map((r) => (
                <tr key={r.id} onClick={() => navigate(`/dealer-eval/${r.id}`)} className="border-t border-slate-100 cursor-pointer" data-testid={`dealer-row-${r.id}`}>
                  <td className="px-5 py-3 font-medium text-slate-800 nx-num">{r.date}</td>
                  <td className="px-4 py-3 font-semibold text-slate-900">{highlight(r.dealer, dq)}</td>
                  <td className="px-4 py-3 text-slate-600">{highlight(r.evaluator, dq) || "—"}</td>
                  {DEALER_GAMES.map((g) => (
                    <td key={g.key} className="px-4 py-3 text-right nx-num font-semibold text-slate-800">
                      {r.avgs[g.key] === null ? <span className="text-slate-400 font-normal">—</span> : fmtPoint(r.avgs[g.key])}
                    </td>
                  ))}
                  <td className="px-4 py-3 text-[0.8rem] text-slate-600">{r.created_by}</td>
                  <td className="px-4 py-3 text-right whitespace-nowrap">
                    <button data-testid={`dealer-pdf-${r.id}`} title="PDF indir" aria-label="PDF indir"
                      onClick={(e) => { e.stopPropagation(); downloadDealerPdf(r.id, r.dealer, r.date).catch(() => toast.error("PDF oluşturulamadı")); }}
                      className="p-1.5 rounded-md text-slate-400 hover:text-slate-900 hover:bg-slate-100 mr-1">
                      <FileDown className="w-4 h-4" />
                    </button>
                    {isAdmin && (
                      <button data-testid={`dealer-delete-${r.id}`} onClick={(e) => { e.stopPropagation(); del(r.id); }}
                              className="p-1.5 rounded-md text-slate-400 hover:text-red-600 hover:bg-red-50" aria-label="Sil">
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
