import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import api from "@/lib/api";
import { useAuth } from "@/contexts/AuthContext";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Plus, Trash2, UserX, MapPin } from "lucide-react";
import Pager, { PAGE_SIZE } from "@/components/Pager";
import { toast } from "sonner";
import PageHeader from "@/components/PageHeader";
import ReportActions from "@/components/ReportActions";
import { DateRange, SearchBox, filterParams, highlight, useDebounced } from "@/components/ListFilters";

export default function Blacklist() {
  const [rows, setRows] = useState([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(0);
  const [query, setQuery] = useState("");
  const [range, setRange] = useState({ from: "", to: "" });
  const navigate = useNavigate();
  const { user } = useAuth();
  const isAdmin = user?.role === "admin";
  const dq = useDebounced(query.trim());

  useEffect(() => { setPage(0); }, [dq, range.from, range.to]);

  const load = useCallback(async () => {
    try {
      const params = filterParams({ q: dq, from: range.from, to: range.to });
      params.set("skip", String(page * PAGE_SIZE));
      params.set("limit", String(PAGE_SIZE));
      const r = await api.get(`/blacklist?${params.toString()}`);
      setRows(r.data);
      setTotal(Number(r.headers["x-total-count"] || 0));
      if (r.data.length === 0 && page > 0) setPage(page - 1);
    } catch {
      setRows([]);
      setTotal(0);
    }
  }, [dq, range.from, range.to, page]);
  useEffect(() => { load(); }, [load]);

  const del = async (id, e) => {
    e?.stopPropagation?.();
    if (!window.confirm("Silinsin mi?")) return;
    await api.delete(`/blacklist/${id}`);
    toast.success("Silindi");
    load();
  };

  return (
    <div className="space-y-6">
      <PageHeader
        icon={UserX}
        eyebrow="Surveillance · Giriş yasakları"
        title="Blacklist"
        description={<>Blacklist talep formları · toplam <b className="text-slate-800">{total}</b> kayıt</>}
        filters={<>
          <SearchBox value={query} onChange={setQuery} placeholder="Ara: isim, Guest ID, konu, karar…" testId="bl-search" width="19rem" />
          <DateRange from={range.from} to={range.to} onChange={setRange} testId="bl-dates" />
        </>}
        actions={<>
          <ReportActions kind="blacklist" title="Blacklist" filters={{ q: dq, ...range }} />
          <Button data-testid="new-blacklist-btn" onClick={() => navigate("/blacklist/new")} className="bg-slate-900 text-white hover:bg-slate-800">
            <Plus className="w-4 h-4 mr-2" /> Yeni Talep
          </Button>
        </>}
      />

      {(dq.length >= 2 || range.from || range.to) && (
        <div className="text-[0.85rem] text-slate-600" data-testid="bl-result-count">
          {dq.length >= 2 && <><b>“{dq}”</b> için </>}<b>{total}</b> sonuç bulundu
        </div>
      )}

      <Card className="overflow-hidden">
        <CardContent className="p-0">
          <table className="w-full text-[0.86rem] nx-table">
            <thead>
              <tr>
                <th className="px-5 py-3.5 text-left w-24">Kayıt No</th>
                <th className="px-4 py-3.5 text-left">Tarih</th>
                <th className="px-4 py-3.5 text-left">Konum</th>
                <th className="px-4 py-3.5 text-left">Konu</th>
                <th className="px-4 py-3.5 text-left">Karar</th>
                <th className="px-4 py-3.5 text-left">Talep Eden</th>
                <th className="px-4 py-3.5 text-left">Misafirler</th>
                <th className="px-4 py-3.5 w-12" />
              </tr>
            </thead>
            <tbody>
              {rows.length === 0 && (
                <tr><td colSpan={8} className="py-16 text-center text-slate-500">Kayıt yok.</td></tr>
              )}
              {rows.map((r) => (
                <tr key={r.id} data-testid="bl-row" onClick={() => navigate(`/blacklist/${r.id}`)} className="border-t border-slate-100 cursor-pointer">
                  <td className="px-5 py-3.5"><span className="font-mono font-bold text-slate-900">#{String(r.details_no).padStart(2, "0")}</span></td>
                  <td className="px-4 py-3.5 whitespace-nowrap font-medium text-slate-800 nx-num">{r.date}</td>
                  <td className="px-4 py-3.5">
                    {r.location ? <span className="inline-flex items-center gap-1.5 text-slate-700"><MapPin className="w-3.5 h-3.5 text-slate-400" />{highlight(r.location, dq)}</span> : <span className="text-slate-400">—</span>}
                  </td>
                  <td className="px-4 py-3.5 font-semibold text-slate-900">{highlight(r.subject, dq)}</td>
                  <td className="px-4 py-3.5">{r.karar && <span className="nx-badge nx-badge-danger">{highlight(r.karar, dq)}</span>}</td>
                  <td className="px-4 py-3.5 text-slate-700">{highlight(r.talep_eden, dq)}</td>
                  <td className="px-4 py-3.5 text-slate-700">
                    {(r.guests || []).filter((g) => g.name || g.guest_id).map((g, i) => (
                      <div key={i}>
                        {highlight(g.name, dq)}{g.guest_id ? <span className="text-slate-500"> · {highlight(g.guest_id, dq)}</span> : null}
                      </div>
                    ))}
                  </td>
                  <td className="px-4 py-3.5 text-right">
                    {isAdmin && (
                      <button data-testid={`bl-delete-${r.id}`} onClick={(e) => del(r.id, e)} className="p-1.5 rounded-md text-slate-400 hover:text-red-600 hover:bg-red-50" aria-label="Sil">
                        <Trash2 className="w-4 h-4" />
                      </button>
                    )}
                  </td>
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
