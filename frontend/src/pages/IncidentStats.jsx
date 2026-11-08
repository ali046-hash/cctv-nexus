import { Fragment, useEffect, useState } from "react";
import { Navigate } from "react-router-dom";
import api from "@/lib/api";
import { useAuth } from "@/contexts/AuthContext";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { BarChart3, FileDown, Search } from "lucide-react";
import { toast } from "sonner";

const MONTHS = ["Oca", "Şub", "Mar", "Nis", "May", "Haz", "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara"];
const fmt = (v) => Number(v || 0).toLocaleString("en-US", { maximumFractionDigits: 0 });
const TH = "px-3 py-2.5 text-left font-semibold whitespace-nowrap";

function SectionTitle({ children }) {
  return <div className="text-xs uppercase tracking-[0.16em] font-semibold text-amber-600 mb-2">{children}</div>;
}

function WritersTable({ stats, onPick }) {
  return (
    <Card className="border-slate-200 overflow-x-auto">
      <table className="w-full text-sm" data-testid="stats-writers-table">
        <thead lang="tr" className="bg-slate-900 text-white text-xs uppercase tracking-wider">
          <tr>
            <th className={TH}>Personel</th>
            {MONTHS.map((m, i) => (
              <th key={m} className={`${TH} text-center cursor-pointer hover:text-amber-300 ${stats.month === stats.months[i] ? "text-amber-300" : ""}`}
                onClick={() => onPick(stats.months[i])} data-testid={`stats-month-col-${i + 1}`}>{m}</th>
            ))}
            <th className={`${TH} text-center`}>Toplam</th>
          </tr>
        </thead>
        <tbody>
          {stats.writers.length === 0 && <tr><td colSpan={14} className="py-8 text-center text-slate-400">Kayıt yok.</td></tr>}
          {stats.writers.map((w) => (
            <tr key={w.name} className="border-t border-slate-100" data-testid="stats-writer-row">
              <td className="px-3 py-2 font-medium whitespace-nowrap">{w.name}</td>
              {w.counts.map((c, i) => (
                <td key={i} className={`px-3 py-2 text-center tabular-nums ${c ? "font-semibold" : "text-slate-300"} ${stats.month === stats.months[i] ? "bg-amber-50" : ""}`}>{c || "–"}</td>
              ))}
              <td className="px-3 py-2 text-center font-bold tabular-nums">{w.total}</td>
            </tr>
          ))}
        </tbody>
        <tfoot className="bg-slate-100 font-bold border-t-2 border-slate-300">
          <tr>
            <td className="px-3 py-2">TOPLAM</td>
            {stats.month_totals.map((c, i) => <td key={i} className="px-3 py-2 text-center tabular-nums">{c}</td>)}
            <td className="px-3 py-2 text-center tabular-nums" data-testid="stats-grand-total">{stats.grand_total}</td>
          </tr>
        </tfoot>
      </table>
    </Card>
  );
}

function BreakdownTable({ groups, withRole, testid, hideTotalValue, search }) {
  const q = (search || "").trim().toLocaleLowerCase("tr-TR");
  const matches = (text) => text.toLocaleLowerCase("tr-TR").includes(q);
  const filtered = q
    ? groups.filter((g) => matches(g.name) || matches(g.role || "") || g.subjects.some((s) => matches(s.subject)))
    : groups;
  const total = filtered.reduce((a, g) => a + g.count, 0);
  const value = filtered.reduce((a, g) => a + g.value, 0);
  const cols = withRole ? 5 : 4;
  return (
    <Card className="border-slate-200 overflow-x-auto">
      <table className="w-full text-sm" data-testid={testid}>
        <thead lang="tr" className="bg-slate-900 text-white text-xs uppercase tracking-wider">
          <tr>
            {withRole && <th className={TH}>Rol</th>}
            <th className={TH}>Personel</th>
            <th className={TH}>Subject</th>
            <th className={`${TH} text-right`}>Rapor</th>
            <th className={`${TH} text-right`}>USD Değer</th>
          </tr>
        </thead>
        <tbody>
          {filtered.length === 0 && <tr><td colSpan={cols} className="py-8 text-center text-slate-400">Kayıt yok.</td></tr>}
          {filtered.map((g) => {
            const subs = q ? g.subjects.filter((s) => matches(s.subject) || matches(g.name) || matches(g.role || "")) : g.subjects;
            const rowSpan = Math.max(subs.length, 1);
            return (
              <Fragment key={`${g.role || ""}|${g.name}`}>
                {subs.length === 0 ? (
                  <tr className="border-t border-slate-200 bg-amber-50/70 font-semibold">
                    {withRole && <td className="px-3 py-2 whitespace-nowrap align-top">{g.role || "—"}</td>}
                    <td className="px-3 py-2 whitespace-nowrap align-top">{g.name}</td>
                    <td className="px-3 py-2 text-slate-400 italic">—</td>
                    <td className="px-3 py-2 text-right tabular-nums">{g.count}</td>
                    <td className="px-3 py-2 text-right tabular-nums">{fmt(g.value)}</td>
                  </tr>
                ) : (
                  subs.map((s, idx) => {
                    const isFirst = idx === 0;
                    return (
                      <tr key={s.subject} className={`${isFirst ? "border-t-2 border-slate-300" : "border-t border-slate-100"}`}>
                        {isFirst && withRole && (
                          <td rowSpan={rowSpan} className="px-3 py-2 whitespace-nowrap align-top bg-amber-50/70 font-semibold border-r border-slate-200">
                            {g.role || "—"}
                          </td>
                        )}
                        {isFirst && (
                          <td rowSpan={rowSpan} className="px-3 py-2 whitespace-nowrap align-top bg-amber-50/70 font-semibold border-r border-slate-200">
                            {g.name}
                          </td>
                        )}
                        <td className="px-3 py-1.5">{s.subject}</td>
                        <td className="px-3 py-1.5 text-right tabular-nums">{s.count}</td>
                        <td className="px-3 py-1.5 text-right tabular-nums">${fmt(s.value)}</td>
                      </tr>
                    );
                  })
                )}
              </Fragment>
            );
          })}
        </tbody>
        <tfoot className="bg-slate-100 font-bold border-t-2 border-slate-300">
          <tr>
            <td className="px-3 py-2" colSpan={cols - 2}>TOPLAM</td>
            <td className="px-3 py-2 text-right tabular-nums">{total}</td>
            <td className="px-3 py-2 text-right tabular-nums">{hideTotalValue ? "—" : "$" + fmt(value)}</td>
          </tr>
        </tfoot>
      </table>
    </Card>
  );
}

export default function IncidentStats() {
  const { user } = useAuth();
  const [years, setYears] = useState([]);
  const [year, setYear] = useState(String(new Date().getFullYear()));
  const [month, setMonth] = useState("all");
  const [stats, setStats] = useState(null);
  const [downloading, setDownloading] = useState(false);
  const [search, setSearch] = useState("");
  const isAdmin = user?.role === "admin";

  useEffect(() => {
    if (isAdmin) api.get("/stats/incidents/years").then((r) => setYears(r.data));
  }, [isAdmin]);

  useEffect(() => {
    if (!isAdmin) return;
    const q = `year=${year}${month !== "all" ? `&month=${month}` : ""}`;
    api.get(`/stats/incidents?${q}`).then((r) => setStats(r.data)).catch(() => toast.error("Yüklenemedi"));
  }, [year, month, isAdmin]);

  if (user && !isAdmin) return <Navigate to="/incidents" replace />;

  const downloadPdf = async () => {
    setDownloading(true);
    try {
      const q = `year=${year}${month !== "all" ? `&month=${month}` : ""}`;
      const r = await api.get(`/stats/incidents/pdf?${q}`, { responseType: "blob" });
      const url = URL.createObjectURL(r.data);
      const a = document.createElement("a");
      a.href = url;
      a.download = `incident_istatistik_${month !== "all" ? month : year}.pdf`;
      a.click();
      URL.revokeObjectURL(url);
    } catch {
      toast.error("İndirme başarısız");
    } finally {
      setDownloading(false);
    }
  };

  const scope = month !== "all" ? `${MONTHS[Number(month.slice(5)) - 1]} ${year}` : `${year} — Tüm Yıl`;

  return (
    <div className="space-y-8">
      <div className="flex items-end justify-between flex-wrap gap-4">
        <div>
          <div className="text-xs uppercase tracking-[0.18em] text-amber-600">Yalnızca Admin</div>
          <h1 className="text-3xl font-semibold flex items-center gap-2"><BarChart3 className="w-7 h-7" /> Incident İstatistikleri</h1>
          {stats && (
            <p className="text-sm text-slate-500 mt-1" data-testid="stats-summary">
              {scope} · <b>{stats.scope_count}</b> rapor · Toplam <b>${fmt(stats.scope_value)}</b>
            </p>
          )}
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          <div className="relative">
            <Search className="absolute left-2 top-1/2 -translate-y-1/2 w-4 h-4 text-slate-400 pointer-events-none" />
            <input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Personel / subject ara…"
              className="h-9 w-64 pl-8 pr-3 text-sm border border-slate-300 rounded-md bg-white focus:border-amber-400 focus:ring-2 focus:ring-amber-100 outline-none"
              data-testid="stats-search" />
          </div>
          <Select value={year} onValueChange={(v) => { setYear(v); setMonth("all"); }}>
            <SelectTrigger className="w-28 bg-white" data-testid="stats-year"><SelectValue /></SelectTrigger>
            <SelectContent>{(years.length ? years : [year]).map((y) => <SelectItem key={y} value={y}>{y}</SelectItem>)}</SelectContent>
          </Select>
          <Select value={month} onValueChange={setMonth}>
            <SelectTrigger className="w-40 bg-white" data-testid="stats-month"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="all">Tüm Yıl</SelectItem>
              {MONTHS.map((m, i) => <SelectItem key={m} value={`${year}-${String(i + 1).padStart(2, "0")}`}>{m}</SelectItem>)}
            </SelectContent>
          </Select>
          <Button variant="outline" onClick={downloadPdf} disabled={downloading} data-testid="stats-pdf">
            <FileDown className="w-4 h-4 mr-2" /> {downloading ? "İndiriliyor…" : "PDF İndir"}
          </Button>
        </div>
      </div>

      {stats && (
        <>
          <section>
            <SectionTitle>Surveillance Personeli — Aylık Incident Sayısı ({year})</SectionTitle>
            <WritersTable stats={stats} onPick={(m) => setMonth(m === month ? "all" : m)} />
          </section>
          <section>
            <SectionTitle>Rapor Yazılan Personel — Subject & USD Değer ({scope})</SectionTitle>
            <BreakdownTable groups={stats.parties} withRole hideTotalValue testid="stats-parties-table" search={search} />
            <p className="text-xs text-slate-500 mt-2" data-testid="stats-parties-note">Not: Bir raporda birden fazla personel varsa raporun USD değeri her personele tam olarak yazılır.</p>
          </section>
          <section>
            <SectionTitle>Raporu Yazan Surveillance Personeli — Subject & USD Değer ({scope})</SectionTitle>
            <BreakdownTable groups={stats.writer_subjects} testid="stats-writer-subjects-table" search={search} />
          </section>
        </>
      )}
    </div>
  );
}
