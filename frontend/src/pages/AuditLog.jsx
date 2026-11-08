import { useEffect, useState } from "react";
import { Navigate } from "react-router-dom";
import api from "@/lib/api";
import { useAuth } from "@/contexts/AuthContext";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { History } from "lucide-react";

const ENTITIES = {
  incident: "Incident Report",
  cashcount: "Cash Count",
  tipcount: "Tip Count",
  blacklist: "Blacklist",
  log: "CCTV Log",
  dealereval: "Dealer Değerlendirme",
  managershift: "Manager Takip",
};
const ACTIONS = {
  create: { label: "Oluşturdu", cls: "bg-emerald-100 text-emerald-800" },
  update: { label: "Düzenledi", cls: "bg-amber-100 text-amber-800" },
  delete: { label: "Sildi", cls: "bg-rose-100 text-rose-800" },
};

const fmtTime = (iso) => new Date(iso).toLocaleString("tr-TR");

function Changes({ changes }) {
  if (!changes?.length) return <span className="text-slate-400">—</span>;
  return (
    <div className="space-y-0.5">
      {changes.map((c, i) => (
        <div key={i} className="text-xs">
          <span className="font-semibold text-slate-700">{c.field}</span>
          {c.old === null && c.new === null ? (
            <span className="text-slate-500"> değişti</span>
          ) : (
            <>
              : <span className="line-through text-rose-600">{c.old || "boş"}</span>
              {" → "}
              <span className="text-emerald-700">{c.new || "boş"}</span>
            </>
          )}
        </div>
      ))}
    </div>
  );
}

const selCls = "h-9 border border-slate-300 rounded-md px-2 text-sm bg-white";

export default function AuditLog() {
  const { user } = useAuth();
  const isAdmin = user?.role === "admin";
  const [rows, setRows] = useState([]);
  const [f, setF] = useState({ entity: "", action: "", username: "", date_from: "", date_to: "" });

  useEffect(() => {
    if (!isAdmin) return;
    const params = Object.fromEntries(Object.entries(f).filter(([, v]) => v));
    api.get("/audit-logs", { params }).then((r) => setRows(r.data));
  }, [f, isAdmin]);

  if (user && !isAdmin) return <Navigate to="/incidents" replace />;
  const set = (k) => (e) => setF((s) => ({ ...s, [k]: e.target.value }));

  return (
    <div className="space-y-4" data-testid="audit-page">
      <div className="flex items-center gap-3">
        <h1 className="text-2xl font-bold text-slate-900 flex items-center gap-3"><History className="w-6 h-6" />Değişiklik Geçmişi</h1>
      </div>
      <div className="flex flex-wrap gap-2 items-center">
        <select className={selCls} value={f.entity} onChange={set("entity")} data-testid="audit-filter-entity">
          <option value="">Tüm modüller</option>
          {Object.entries(ENTITIES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <select className={selCls} value={f.action} onChange={set("action")} data-testid="audit-filter-action">
          <option value="">Tüm işlemler</option>
          {Object.entries(ACTIONS).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
        </select>
        <Input className="w-40 h-9" placeholder="Kullanıcı" value={f.username} onChange={set("username")} data-testid="audit-filter-user" />
        <Input type="date" className="w-40 h-9" value={f.date_from} onChange={set("date_from")} data-testid="audit-filter-from" />
        <Input type="date" className="w-40 h-9" value={f.date_to} onChange={set("date_to")} data-testid="audit-filter-to" />
      </div>
      <Card>
        <CardContent className="p-0 overflow-x-auto">
          <table className="w-full text-sm" data-testid="audit-table">
            <thead className="bg-slate-100 text-slate-600 text-xs uppercase">
              <tr>
                <th className="px-4 py-2 text-left">Zaman</th>
                <th className="px-4 py-2 text-left">Kullanıcı</th>
                <th className="px-4 py-2 text-left">İşlem</th>
                <th className="px-4 py-2 text-left">Modül</th>
                <th className="px-4 py-2 text-left">Kayıt</th>
                <th className="px-4 py-2 text-left">Değişiklikler</th>
              </tr>
            </thead>
            <tbody>
              {rows.length === 0 && (
                <tr><td colSpan={6} className="px-4 py-8 text-center text-slate-400">Kayıt yok</td></tr>
              )}
              {rows.map((r) => (
                <tr key={r.id} className="border-t border-slate-100 align-top" data-testid="audit-row">
                  <td className="px-4 py-2 whitespace-nowrap text-slate-600">{fmtTime(r.at)}</td>
                  <td className="px-4 py-2 font-medium uppercase">{r.username}</td>
                  <td className="px-4 py-2">
                    <span className={`text-xs px-2 py-0.5 rounded ${ACTIONS[r.action]?.cls}`}>{ACTIONS[r.action]?.label}</span>
                  </td>
                  <td className="px-4 py-2 whitespace-nowrap">{ENTITIES[r.entity] || r.entity}</td>
                  <td className="px-4 py-2 whitespace-nowrap">{r.label}</td>
                  <td className="px-4 py-2 break-all max-w-[480px]"><Changes changes={r.changes} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </CardContent>
      </Card>
    </div>
  );
}
