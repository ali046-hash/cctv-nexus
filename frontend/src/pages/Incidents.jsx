import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import StatCard, { STAT_ICONS } from "@/components/StatCard";
import api from "@/lib/api";
import { useAuth } from "@/contexts/AuthContext";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Plus, ShieldAlert, Trash2, Download } from "lucide-react";
import { toast } from "sonner";
import { TID } from "@/constants/testIds";
import MonthTabs, { currentMonth } from "@/components/MonthTabs";

export default function Incidents() {
  const [rows, setRows] = useState([]);
  const [month, setMonth] = useState(currentMonth());
  const [downloading, setDownloading] = useState(false);
  const navigate = useNavigate();
  const { user } = useAuth();
  const isAdmin = user?.role === "admin";

  const load = (m) => {
    if (!m) return;
    api.get(`/incidents?month=${m}`).then((r) => setRows(r.data)).catch(() => setRows([]));
  };
  useEffect(() => { load(month); }, [month]);

  const del = async (id) => {
    if (!window.confirm("Delete?")) return;
    await api.delete(`/incidents/${id}`);
    toast.success("Deleted");
    load(month);
  };

  const downloadMonthly = async () => {
    if (!month) return;
    setDownloading(true);
    try {
      const r = await api.get(`/incidents/monthly-excel?month=${month}`, { responseType: "blob" });
      const url = URL.createObjectURL(r.data);
      const a = document.createElement("a");
      a.href = url;
      a.download = `incidents_${month}.pdf`;
      a.click();
      URL.revokeObjectURL(url);
      toast.success(`${month} raporu indirildi`);
    } catch (e) {
      toast.error("İndirme başarısız");
    } finally {
      setDownloading(false);
    }
  };

  const stats = rows.reduce(
    (acc, r) => {
      acc.total += 1;
      if (r.correct === "Yes") acc.correct += 1;
      if (r.correct === "No") acc.wrong += 1;
      acc.value += Number(r.value || 0);
      return acc;
    },
    { total: 0, correct: 0, wrong: 0, value: 0 }
  );

  return (
    <div className="space-y-6">
      <div className="flex items-end justify-between">
        <div>
          <div className="text-xs uppercase tracking-[0.18em] text-amber-600">Surveillance</div>
          <h1 className="text-3xl font-semibold flex items-center gap-2">
            <ShieldAlert className="w-7 h-7" /> Incident Reports
          </h1>
          <p className="text-sm text-slate-500 mt-1">All reports stored from every workstation.</p>
        </div>
        <Button
          data-testid={TID.newIncidentBtn}
          onClick={() => navigate("/incidents/new")}
          className="bg-slate-900 text-white hover:bg-slate-800"
        >
          <Plus className="w-4 h-4 mr-2" /> New Report
        </Button>
      </div>

      <MonthTabs endpoint="/incidents/months" value={month} onChange={setMonth} />

      <div className="flex justify-end">
        <Button
          variant="outline"
          size="sm"
          onClick={downloadMonthly}
          disabled={downloading || rows.length === 0}
          data-testid="incidents-monthly-download"
        >
          <Download className="w-4 h-4 mr-2" />
          {downloading ? "İndiriliyor…" : "Aylık Raporu İndir"}
        </Button>
      </div>

      {/* Month summary */}
      <div className="grid grid-cols-4 gap-3">
        <SummaryStat label="Toplam Rapor" value={stats.total} />
        <SummaryStat label="Correct (Yes)" value={stats.correct} accent="emerald" />
        <SummaryStat label="Correct (No)" value={stats.wrong} accent="red" />
        <SummaryStat label="Toplam Tutar" value={stats.value.toLocaleString("tr-TR")} accent="amber" />
      </div>

      <Card className="border-slate-200">
        <CardContent className="p-0">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-slate-50 text-slate-600 uppercase text-xs tracking-wider">
                <tr>
                  <th className="px-4 py-3 text-left">No</th>
                  <th className="px-4 py-3 text-left">Date</th>
                  <th className="px-4 py-3 text-left">Time</th>
                  <th className="px-4 py-3 text-left">Location</th>
                  <th className="px-4 py-3 text-left">Subject</th>
                  <th className="px-4 py-3 text-right">Value</th>
                  <th className="px-4 py-3 text-center">Correct</th>
                  <th className="px-4 py-3 text-left">By</th>
                  <th className="px-4 py-3"></th>
                </tr>
              </thead>
              <tbody>
                {rows.length === 0 && (
                  <tr>
                    <td colSpan="9" className="text-center text-slate-400 py-12">
                      Bu ay için henüz kayıt yok.
                    </td>
                  </tr>
                )}
                {rows.map((r) => (
                  <tr
                    key={r.id}
                    data-testid={TID.incidentRow}
                    className="border-t border-slate-100 hover:bg-amber-50/40 cursor-pointer"
                    onClick={() => navigate(`/incidents/${r.id}`)}
                  >
                    <td className="px-4 py-3 font-mono font-semibold text-slate-900">
                      {String(r.report_no).padStart(2, "0")}
                    </td>
                    <td className="px-4 py-3">{r.date}</td>
                    <td className="px-4 py-3">{r.time}</td>
                    <td className="px-4 py-3 font-medium">{r.location}</td>
                    <td className="px-4 py-3">{r.subject}</td>
                    <td className="px-4 py-3 text-right tabular-nums">
                      {r.value ? Number(r.value).toLocaleString("tr-TR") : "-"}
                    </td>
                    <td className="px-4 py-3 text-center">
                      {r.correct === "Yes" && (
                        <span className="inline-block px-2 py-0.5 rounded bg-emerald-100 text-emerald-700 text-xs">
                          Yes
                        </span>
                      )}
                      {r.correct === "No" && (
                        <span className="inline-block px-2 py-0.5 rounded bg-red-100 text-red-700 text-xs">
                          No
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3 text-xs text-slate-500">{r.created_by}</td>
                    <td className="px-4 py-3 text-right">
                      {isAdmin && (
<button data-testid={`incident-delete-${r.id}`}
                        onClick={(e) => { e.stopPropagation(); del(r.id); }}
                        className="text-slate-400 hover:text-red-600"
                        title="Delete"
                      >
                        <Trash2 className="w-4 h-4" />
                      </button>
)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}

function SummaryStat({ label, value, accent }) {
  const map = {
    emerald: ["emerald", STAT_ICONS.CheckCircle2],
    red: ["red", STAT_ICONS.XCircle],
    amber: ["amber", STAT_ICONS.Coins],
  };
  const [tint, icon] = map[accent] || ["blue", STAT_ICONS.FileText];
  return <StatCard label={label} value={value} tint={tint} icon={icon} testId={`stat-${label}`} />;
}
