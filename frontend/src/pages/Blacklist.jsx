import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import api from "@/lib/api";
import { useAuth } from "@/contexts/AuthContext";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Card, CardContent } from "@/components/ui/card";
import { Plus, Trash2, UserX, Search, X } from "lucide-react";
import { toast } from "sonner";

export default function Blacklist() {
  const [rows, setRows] = useState([]);
  const [query, setQuery] = useState("");
  const [debouncedQ, setDebouncedQ] = useState("");
  const navigate = useNavigate();
  const { user } = useAuth();
  const isAdmin = user?.role === "admin";

  useEffect(() => {
    const t = setTimeout(() => setDebouncedQ(query.trim()), 300);
    return () => clearTimeout(t);
  }, [query]);

  const load = useCallback(async () => {
    try {
      const params = debouncedQ.length >= 2 ? `?q=${encodeURIComponent(debouncedQ)}` : "";
      const r = await api.get(`/blacklist${params}`);
      setRows(r.data);
    } catch {
      setRows([]);
    }
  }, [debouncedQ]);
  useEffect(() => { load(); }, [load]);

  const del = async (id, e) => {
    e?.stopPropagation?.();
    if (!window.confirm("Silinsin mi?")) return;
    await api.delete(`/blacklist/${id}`);
    toast.success("Silindi");
    load();
  };

  const hi = (text) => {
    if (!debouncedQ || !text) return text || "";
    const esc = debouncedQ.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const parts = String(text).split(new RegExp(`(${esc})`, "ig"));
    return parts.map((p, i) =>
      p.toLowerCase() === debouncedQ.toLowerCase()
        ? <mark key={i} className="bg-yellow-200 text-slate-900 px-0.5 rounded">{p}</mark>
        : <span key={i}>{p}</span>
    );
  };

  return (
    <div className="space-y-6">
      <div className="flex items-end justify-between flex-wrap gap-4">
        <div>
          <div className="text-xs uppercase tracking-[0.18em] text-amber-600">Surveillance</div>
          <h1 className="text-3xl font-semibold flex items-center gap-2">
            <UserX className="w-7 h-7" /> Blacklist
          </h1>
          <p className="text-sm text-slate-500 mt-1">
            BLACKLİST TALEP FORMU — tüm kayıtlar <b>{rows.length}</b>
          </p>
        </div>
        <Button
          data-testid="new-blacklist-btn"
          onClick={() => navigate("/blacklist/new")}
          className="bg-slate-900 text-white hover:bg-slate-800"
        >
          <Plus className="w-4 h-4 mr-2" /> Yeni Talep
        </Button>
      </div>

      {/* Global search */}
      <div className="relative max-w-xl">
        <Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
        <Input
          data-testid="bl-search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Ara: isim, Guest ID, subject, konum, karar…"
          className="pl-10 pr-10 h-11 text-sm"
        />
        {query && (
          <button
            onClick={() => setQuery("")}
            className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-900"
          >
            <X className="w-4 h-4" />
          </button>
        )}
      </div>

      {debouncedQ.length >= 2 && (
        <div className="text-sm text-slate-600">
          <b>"{debouncedQ}"</b> için <b>{rows.length}</b> sonuç bulundu
        </div>
      )}

      <Card className="border-slate-200">
        <CardContent className="p-0">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-slate-600 uppercase text-xs tracking-wider">
              <tr>
                <th className="px-4 py-3 text-left w-24 whitespace-nowrap">Details #</th>
                <th className="px-4 py-3 text-left">Date</th>
                <th className="px-4 py-3 text-left">Location</th>
                <th className="px-4 py-3 text-left">Subject</th>
                <th className="px-4 py-3 text-left">Karar</th>
                <th className="px-4 py-3 text-left">Talep Eden</th>
                <th className="px-4 py-3 text-left">Guests</th>
                <th className="px-4 py-3"></th>
              </tr>
            </thead>
            <tbody>
              {rows.length === 0 && (
                <tr><td colSpan={8} className="py-10 text-center text-slate-400">Kayıt yok.</td></tr>
              )}
              {rows.map((r) => (
                <tr
                  key={r.id}
                  data-testid="bl-row"
                  onClick={() => navigate(`/blacklist/${r.id}`)}
                  className="border-t border-slate-100 hover:bg-amber-50/40 cursor-pointer"
                >
                  <td className="px-4 py-3 font-mono font-semibold">{String(r.details_no).padStart(2, "0")}</td>
                  <td className="px-4 py-3 whitespace-nowrap">{r.date}</td>
                  <td className="px-4 py-3">{hi(r.location)}</td>
                  <td className="px-4 py-3">{hi(r.subject)}</td>
                  <td className="px-4 py-3">
                    {r.karar && <span className="inline-block px-2 py-0.5 rounded bg-red-100 text-red-700 text-xs">{hi(r.karar)}</span>}
                  </td>
                  <td className="px-4 py-3">{hi(r.talep_eden)}</td>
                  <td className="px-4 py-3">
                    {(r.guests || []).filter((g) => g.name || g.guest_id).map((g, i) => (
                      <div key={i}>
                        {hi(g.name)}{g.guest_id ? <> · {hi(g.guest_id)}</> : null}
                      </div>
                    ))}
                  </td>
                  <td className="px-4 py-3 text-right">
                    {isAdmin && (
<button data-testid={`bl-delete-${r.id}`} onClick={(e) => del(r.id, e)} className="text-slate-400 hover:text-red-600">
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
