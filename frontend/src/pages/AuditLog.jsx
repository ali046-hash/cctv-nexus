import { useEffect, useState } from "react";
import { Navigate } from "react-router-dom";
import api from "@/lib/api";
import { useAuth } from "@/contexts/AuthContext";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { History, ShieldCheck, ShieldAlert } from "lucide-react";
import Pager, { PAGE_SIZE } from "@/components/Pager";
import PageHeader from "@/components/PageHeader";
import ReportActions from "@/components/ReportActions";
import { DateRange, SearchBox, highlight, useDebounced } from "@/components/ListFilters";

const ENTITIES = {
  incident: "Incident Report",
  cashcount: "Cash Count",
  tipcount: "Tip Count",
  blacklist: "Blacklist",
  log: "CCTV Log",
  note: "Kendime Not",
  dealereval: "Dealer Değerlendirme",
  managershift: "Manager Takip",
  auth: "Oturum",
  user: "Kullanıcı",
  backup: "Yedekleme",
  email: "E-posta",
};
const ACTIONS = {
  create: { label: "Oluşturdu", cls: "nx-badge-success" },
  update: { label: "Düzenledi", cls: "nx-badge-warning" },
  delete: { label: "Sildi", cls: "nx-badge-danger" },
  login: { label: "Giriş yaptı", cls: "nx-badge-info" },
  "login-failed": { label: "Hatalı giriş", cls: "nx-badge-danger" },
  "login-locked": { label: "Giriş kilitlendi", cls: "nx-badge-danger" },
  logout: { label: "Çıkış yaptı", cls: "nx-badge-neutral" },
  "sessions-revoked": { label: "Oturumları kapattı", cls: "nx-badge-gold" },
  send: { label: "Gönderdi", cls: "nx-badge-info" },
};

// Where an entry came from: IP, browser and login session (admin logins, and every change)
function Origin({ r }) {
  if (!r.ip && !r.sid) return null;
  return (
    <div className="text-[0.7rem] text-slate-500 mt-0.5" data-testid="audit-origin">
      {[r.ip, r.browser, r.sid ? `oturum ${r.sid.slice(0, 8)}` : null].filter(Boolean).join(" · ")}
    </div>
  );
}

const fmtTime = (iso) => new Date(iso).toLocaleString("tr-TR");

function Changes({ changes }) {
  if (!changes?.length) return <span className="text-slate-400">—</span>;
  return (
    <div className="space-y-0.5">
      {changes.map((c, i) => (
        <div key={i} className="text-[0.76rem]">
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

const selCls = "nx-field text-[0.84rem] pr-2";

export default function AuditLog() {
  const { user } = useAuth();
  const isAdmin = user?.role === "admin";
  const [rows, setRows] = useState([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(0);
  const [chain, setChain] = useState(null);
  const [q, setQ] = useState("");
  const [range, setRange] = useState({ from: "", to: "" });
  const [f, setF] = useState({ entity: "", action: "", username: "" });
  const dq = useDebounced(q);

  useEffect(() => {
    if (!isAdmin) return undefined;
    let active = true;
    const params = {
      ...Object.fromEntries(Object.entries(f).filter(([, v]) => v)),
      skip: page * PAGE_SIZE,
      limit: PAGE_SIZE,
    };
    if (dq.trim().length >= 2) params.q = dq.trim();
    if (range.from) params.date_from = range.from;
    if (range.to) params.date_to = range.to;
    api.get("/audit-logs", { params }).then((r) => {
      if (!active) return;
      setRows(r.data);
      setTotal(Number(r.headers["x-total-count"] || 0));
    });
    return () => { active = false; };
  }, [f, page, isAdmin, dq, range.from, range.to]);

  useEffect(() => {
    if (isAdmin) api.get("/audit-logs/verify").then((r) => setChain(r.data)).catch(() => setChain(null));
  }, [isAdmin]);
  useEffect(() => { setPage(0); }, [dq, range.from, range.to]);

  if (user && !isAdmin) return <Navigate to="/incidents" replace />;
  const set = (k) => (e) => {
    setPage(0);
    setF((s) => ({ ...s, [k]: e.target.value }));
  };

  return (
    <div className="space-y-5" data-testid="audit-page">
      <PageHeader
        icon={History}
        eyebrow="Yönetim · Denetim kaydı"
        title="Değişiklik Geçmişi"
        description={chain && (chain.ok
          ? <span className="inline-flex items-center gap-1.5 text-emerald-700" data-testid="audit-chain-ok"><ShieldCheck className="w-4 h-4" /> Denetim zinciri sağlam · {chain.checked} zincirli kayıt</span>
          : <span className="inline-flex items-center gap-1.5 text-red-600" data-testid="audit-chain-broken"><ShieldAlert className="w-4 h-4" /> Denetim zincirinde sorun var</span>)}
        filters={<>
          <SearchBox value={q} onChange={setQ} placeholder="Ara: kayıt, kullanıcı, modül…" testId="audit-search" />
          <DateRange from={range.from} to={range.to} onChange={(v) => { setPage(0); setRange(v); }} testId="audit-dates" />
        </>}
        actions={<ReportActions kind="audit" title="Değişiklik Geçmişi" filters={{ q: dq, ...range }} />}
      />
      <div className="flex flex-wrap gap-2 items-center">
        <select className={selCls} value={f.entity} onChange={set("entity")} data-testid="audit-filter-entity" aria-label="Modül">
          <option value="">Tüm modüller</option>
          {Object.entries(ENTITIES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <select className={selCls} value={f.action} onChange={set("action")} data-testid="audit-filter-action" aria-label="İşlem">
          <option value="">Tüm işlemler</option>
          {Object.entries(ACTIONS).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
        </select>
        <Input className="w-44" placeholder="Kullanıcı adı" value={f.username} onChange={set("username")} data-testid="audit-filter-user" />
        <span className="ml-auto text-[0.82rem] text-slate-500"><b className="text-slate-900">{total}</b> kayıt</span>
      </div>
      <Card className="overflow-hidden">
        <CardContent className="p-0 overflow-x-auto">
          <table className="w-full text-[0.86rem] nx-table" data-testid="audit-table">
            <thead>
              <tr>
                <th className="px-5 py-3.5 text-left">Zaman</th>
                <th className="px-4 py-3.5 text-left">Kullanıcı</th>
                <th className="px-4 py-3.5 text-left">İşlem</th>
                <th className="px-4 py-3.5 text-left">Modül</th>
                <th className="px-4 py-3.5 text-left">Kayıt</th>
                <th className="px-4 py-3.5 text-left">Değişiklikler</th>
              </tr>
            </thead>
            <tbody>
              {rows.length === 0 && (
                <tr><td colSpan={6} className="px-4 py-16 text-center text-slate-500">Kayıt yok</td></tr>
              )}
              {rows.map((r) => (
                <tr key={r.id} className="border-t border-slate-100 align-top" data-testid="audit-row">
                  <td className="px-5 py-3 whitespace-nowrap text-slate-600 nx-num">{fmtTime(r.at)}</td>
                  <td className="px-4 py-3 font-semibold uppercase text-slate-800">{highlight(r.username, dq)}</td>
                  <td className="px-4 py-3">
                    <span className={`nx-badge ${ACTIONS[r.action]?.cls || "nx-badge-neutral"}`}>{ACTIONS[r.action]?.label || r.action}</span>
                  </td>
                  <td className="px-4 py-3 whitespace-nowrap text-slate-700">{ENTITIES[r.entity] || r.entity}</td>
                  <td className="px-4 py-3 text-slate-800">{highlight(r.label, dq)}<Origin r={r} /></td>
                  <td className="px-4 py-3 break-all max-w-[30rem]"><Changes changes={r.changes} /></td>
                </tr>
              ))}
            </tbody>
          </table>
          <Pager page={page} total={total} shown={rows.length} onPage={setPage} />
        </CardContent>
      </Card>
    </div>
  );
}
