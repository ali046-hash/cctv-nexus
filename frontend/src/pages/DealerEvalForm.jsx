import { useEffect, useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import api from "@/lib/api";
import { useLookups } from "@/lib/lookups";
import { useAutosave } from "@/lib/autosave";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { ArrowLeft, Save, UserCheck, Eraser, FileDown } from "lucide-react";
import { toast } from "sonner";
import {
  DEALER_GAMES, SUMMARY_COUNTS, THRESHOLD_MIN, emptyGames, emptyRow, normalizeGames,
  activeMinutes, hasTimes, rowPoint, summaryFor, gameAverage, fmtMin, fmtPoint, durationTone,
  downloadDealerPdf,
} from "@/lib/dealerCalc";

const todayStr = () => new Date().toISOString().slice(0, 10);
const COLS = ["count", "spins", "start", "end"];

export default function DealerEvalForm() {
  const { id } = useParams();
  const navigate = useNavigate();
  const isNew = !id || id === "new";
  const lookups = useLookups();

  const [form, setForm] = useState({ date: todayStr(), dealer: "", evaluator: "", notes: "", games: emptyGames() });
  const [saving, setSaving] = useState(false);
  const [pdfBusy, setPdfBusy] = useState(false);
  const [loaded, setLoaded] = useState(isNew);

  useEffect(() => {
    if (isNew) return;
    api.get(`/dealer-evals/${id}`)
      .then((r) => {
        setForm({
          date: r.data.date || todayStr(),
          dealer: r.data.dealer || "",
          evaluator: r.data.evaluator || "",
          notes: r.data.notes || "",
          games: normalizeGames(r.data.games),
        });
        setLoaded(true);
      })
      .catch((err) => {
        toast.error(err.response?.status === 404 ? "Kayıt bulunamadı — silinmiş olabilir." : "Kayıt yüklenemedi");
        navigate("/dealer-eval", { replace: true });
      });
  }, [id, isNew, navigate]);

  const setCell = (game, idx, key, value) =>
    setForm((f) => {
      const rows = [...f.games[game]];
      rows[idx] = { ...rows[idx], [key]: value };
      return { ...f, games: { ...f.games, [game]: rows } };
    });

  const clearGame = (game) => {
    if (!window.confirm("Bu oyunun tüm satırları temizlensin mi?")) return;
    setForm((f) => ({ ...f, games: { ...f.games, [game]: f.games[game].map(emptyRow) } }));
  };

  // Returns the record id on success, null otherwise
  const save = async ({ auto = false } = {}) => {
    if (!form.dealer.trim()) {
      if (!auto) toast.error("Dealer adı girin");
      return null;
    }
    setSaving(true);
    try {
      const games = Object.fromEntries(Object.entries(form.games).map(([k, rows]) => [k, rows.map((r) => ({
        count: r.count === "" ? null : Number(r.count),
        spins: r.spins === "" ? null : Number(r.spins),
        start: r.start || "",
        end: r.end || "",
      }))]));
      const payload = { date: form.date, dealer: form.dealer.trim(), evaluator: form.evaluator, notes: form.notes, games };
      const resp = isNew ? await api.post("/dealer-evals", payload) : await api.put(`/dealer-evals/${id}`, payload);
      toast.success(auto ? "Otomatik kaydedildi" : "Kaydedildi");
      if (isNew) navigate(`/dealer-eval/${resp.data.id}`, { replace: true });
      return resp.data.id;
    } catch (e) {
      toast.error(e.response?.data?.detail || "Kaydedilemedi");
      return null;
    } finally {
      setSaving(false);
    }
  };

  // PDF always reflects what is on screen: save first, then download
  const downloadPdf = async () => {
    const rid = await save();
    if (!rid) return;
    setPdfBusy(true);
    try {
      await downloadDealerPdf(rid, form.dealer, form.date);
    } catch {
      toast.error("PDF oluşturulamadı");
    } finally {
      setPdfBusy(false);
    }
  };

  const autosaveRef = useAutosave(save, loaded);

  if (!loaded) return <div className="text-slate-500">Yükleniyor…</div>;

  const dealers = lookups?.dealers || [];
  const team = lookups?.team_members || [];

  return (
    <div className="space-y-5" ref={autosaveRef} data-testid="dealer-eval-form">
      <div className="flex items-center justify-between gap-4 flex-wrap">
        <div>
          <button onClick={() => navigate("/dealer-eval")} className="text-sm text-slate-500 hover:text-slate-900 inline-flex items-center gap-1">
            <ArrowLeft className="w-4 h-4" /> Geri
          </button>
          <h1 className="text-2xl font-semibold mt-1 flex items-center gap-3"><UserCheck className="w-6 h-6" /> Dealer Değerlendirme</h1>
        </div>
        <div className="flex gap-2">
          <Button data-testid="dealer-save" onClick={() => save()} disabled={saving} className="bg-slate-900 text-white hover:bg-slate-800">
            <Save className="w-4 h-4 mr-2" /> {isNew ? "Kaydet" : "Güncelle"}
          </Button>
          <Button data-testid="dealer-pdf" onClick={downloadPdf} disabled={saving || pdfBusy} variant="outline">
            <FileDown className="w-4 h-4 mr-2" /> {pdfBusy ? "Hazırlanıyor…" : "PDF"}
          </Button>
        </div>
      </div>

      {/* Header strip */}
      <div className="border-2 border-slate-900 bg-white grid grid-cols-1 md:grid-cols-[160px_1fr_1fr] text-xs">
        <Hdr>Tarih</Hdr>
        <Hdr>Dealer</Hdr>
        <Hdr>Değerlendiren</Hdr>
        <div className="p-1.5 border-r border-slate-300">
          <Input type="date" value={form.date} onChange={(e) => setForm((f) => ({ ...f, date: e.target.value }))}
            className="h-8 text-xs font-mono" data-testid="dealer-date" />
        </div>
        <div className="p-1.5 border-r border-slate-300">
          <Input list="dealer-options" value={form.dealer} placeholder="Dealer adı / sicil"
            onChange={(e) => setForm((f) => ({ ...f, dealer: e.target.value }))} className="h-8 text-sm" data-testid="dealer-name" />
          <datalist id="dealer-options">{dealers.map((d) => <option key={d} value={d} />)}</datalist>
        </div>
        <div className="p-1.5">
          <Input list="evaluator-options" value={form.evaluator} placeholder="Surveillance personeli"
            onChange={(e) => setForm((f) => ({ ...f, evaluator: e.target.value }))} className="h-8 text-sm" data-testid="dealer-evaluator" />
          <datalist id="evaluator-options">{team.map((d) => <option key={d} value={d} />)}</datalist>
        </div>
      </div>

      <div className="text-xs text-slate-500 flex flex-wrap items-center gap-3">
        <span>Aktif süre renkleri:</span>
        <span className="px-2 py-0.5 rounded bg-[#FFC7CE] text-[#9C0006]">{THRESHOLD_MIN} dk altı</span>
        <span className="px-2 py-0.5 rounded bg-[#FFEB9C] text-[#9C5700]">{THRESHOLD_MIN} dk üstü</span>
        <span className="px-2 py-0.5 rounded bg-[#C6EFCE] text-[#006100]">00:00</span>
        <span className="text-slate-500">· Point = (oyuncu/box × spin/el ÷ 1000) ÷ aktif süre (gün)</span>
      </div>

      {DEALER_GAMES.map((g) => (
        <GameBlock key={g.key} game={g} rows={form.games[g.key]} onCell={setCell} onClear={() => clearGame(g.key)} />
      ))}

      <div className="border-2 border-slate-900 bg-white">
        <Hdr>Notlar</Hdr>
        <Textarea rows={3} value={form.notes} onChange={(e) => setForm((f) => ({ ...f, notes: e.target.value }))}
          className="border-0 rounded-none text-sm" placeholder="Değerlendirme notları…" data-testid="dealer-notes" />
      </div>
    </div>
  );
}

function GameBlock({ game, rows, onCell, onClear }) {
  const summary = useMemo(() => SUMMARY_COUNTS.map((n) => summaryFor(rows, n)), [rows]);
  const avg = gameAverage(rows);

  const onKey = (e, idx, col) => {
    const isNum = col === "count" || col === "spins";
    let next = null;
    if (e.key === "Enter" || (isNum && e.key === "ArrowDown")) next = idx + 1;
    else if (isNum && e.key === "ArrowUp") next = idx - 1;
    if (next === null) return;
    e.preventDefault();
    const el = document.querySelector(`[data-dg="${game.key}"][data-r="${next}"][data-c="${col}"]`);
    if (el) el.focus();
  };

  return (
    <section className="nx-card overflow-hidden" data-testid={`dealer-block-${game.key}`}>
      <div className="flex items-center justify-between bg-slate-900 text-amber-400 px-3 py-2">
        <div className="text-lg font-bold tracking-wide">{game.name}</div>
        <div className="flex items-center gap-3 text-xs">
          <span className="text-slate-300">Ortalama Point: <b className="text-white tabular-nums" data-testid={`dealer-avg-${game.key}`}>{avg === null ? "—" : fmtPoint(avg)}</b></span>
          <button onClick={onClear} className="inline-flex items-center gap-1 text-slate-300 hover:text-white" title="Temizle">
            <Eraser className="w-3.5 h-3.5" /> Temizle
          </button>
        </div>
      </div>

      <div className="flex flex-col xl:flex-row gap-4 p-3 overflow-x-auto">
        {/* Entry grid (Excel B:G) */}
        <table className="text-xs border border-slate-300 shrink-0">
          <thead className="bg-slate-100 text-slate-700">
            <tr>
              <th className="px-1 py-1.5 w-7">#</th>
              <th className="px-1 py-1.5 w-20">{game.countLabel}</th>
              <th className="px-1 py-1.5 w-20">Spin / El</th>
              <th className="px-1 py-1.5 w-24">Giriş Saati</th>
              <th className="px-1 py-1.5 w-24">Çıkış Saati</th>
              <th className="px-1 py-1.5 w-20">Aktif Süre</th>
              <th className="px-1 py-1.5 w-20">Point</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => {
              const filled = hasTimes(r);
              return (
                <tr key={i} className="border-t border-slate-200">
                  <td className="px-1 text-center text-slate-500 tabular-nums">{i + 1}</td>
                  {COLS.map((c) => (
                    <td key={c} className="p-0.5">
                      <input
                        type={c === "start" || c === "end" ? "time" : "number"}
                        min={c === "count" || c === "spins" ? "0" : undefined}
                        value={r[c] ?? ""}
                        onChange={(e) => onCell(game.key, i, c, e.target.value)}
                        onKeyDown={(e) => onKey(e, i, c)}
                        data-dg={game.key} data-r={i} data-c={c}
                        data-testid={`dealer-${game.key}-${i}-${c}`}
                        className="w-full h-7 px-1.5 border border-slate-200 rounded-sm text-right tabular-nums focus:outline-none focus:ring-2 focus:ring-amber-400 bg-white"
                      />
                    </td>
                  ))}
                  <td className={`px-2 text-center tabular-nums font-semibold ${durationTone(r)}`} data-testid={`dealer-${game.key}-${i}-time`}>
                    {filled ? fmtMin(activeMinutes(r)) : <span className="text-slate-500 font-normal">00:00</span>}
                  </td>
                  <td className="px-2 text-right tabular-nums font-semibold" data-testid={`dealer-${game.key}-${i}-point`}>
                    {filled ? fmtPoint(rowPoint(r)) : <span className="text-slate-500 font-normal">0,00</span>}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>

        {/* Summary (Excel H:J) */}
        <table className="text-sm border border-sky-300 self-start shrink-0" data-testid={`dealer-summary-${game.key}`}>
          <thead className="bg-sky-100 text-red-600">
            <tr>
              <th className="px-3 py-2">{game.countLabel}</th>
              <th className="px-3 py-2">Avg Point</th>
              <th className="px-3 py-2">Avg Time</th>
            </tr>
          </thead>
          <tbody>
            {summary.map((s) => (
              <tr key={s.n} className={`border-t border-sky-100 ${s.n % 2 ? "bg-slate-50" : "bg-white"}`}>
                <td className="px-3 py-1.5 text-center font-semibold">{s.n}</td>
                <td className="px-3 py-1.5 text-right tabular-nums" data-testid={`dealer-sum-${game.key}-${s.n}-point`}>{fmtPoint(s.avgPoint)}</td>
                <td className="px-3 py-1.5 text-right tabular-nums" data-testid={`dealer-sum-${game.key}-${s.n}-time`}>{fmtMin(s.avgMin)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function Hdr({ children }) {
  return <div className="bg-slate-900 text-amber-400 font-semibold uppercase tracking-wider px-2 py-1.5 text-[11px]">{children}</div>;
}
