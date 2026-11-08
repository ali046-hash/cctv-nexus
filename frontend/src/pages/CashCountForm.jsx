import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import api, { API } from "@/lib/api";
import { useAuth } from "@/contexts/AuthContext";
import { useLookups } from "@/lib/lookups";
import { tableCalc, fmt, fmt0, fmtPct, sumDenoms } from "@/lib/cashCalc";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import NumInput from "@/components/NumInput";
import { useLiveCash, EditorsContext, EditingBadge } from "@/lib/liveCash";
import { useAutosave } from "@/lib/autosave";
import { Save, Copy, Mail, Send, FileSpreadsheet, ArrowLeft, ChevronDown, ChevronRight, Wallet } from "lucide-react";
import { toast } from "sonner";
import { TID } from "@/constants/testIds";
import SendEmailDialog from "@/components/SendEmailDialog";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs";

const todayStr = () => new Date().toISOString().slice(0, 10);

// Build empty per-table list for all 87 tables — pre-loaded with Floats default chip inventory
function buildTables(GAMES, FLOATS = {}) {
  const out = [];
  GAMES.forEach((g) => {
    for (let i = 1; i <= g.tables; i++) {
      const tableKey = `${g.name} - ${i}`;
      const defaultPlaque = FLOATS[tableKey] || {};
      out.push({
        game_code: g.code, table_no: i,
        float_qty: { ...defaultPlaque },  // Float starting chip qty (from Floats sheet, used in Tables Close grid)
        plaque: {},                        // AR/BJ/etc. Cash Count Sheet — manual Plaque chip input at close time
        close: {},                         // Tables Close — closing chip qty per denom
        close_time: "",                    // Tables Close — closing time
        cash_usd: {}, cash_eur: {}, cash_try: {}, cash_gbp: {},
        slips: [], fill: 0, credit: 0,
      });
    }
  });
  return out;
}

export default function CashCountForm() {
  const { id } = useParams();
  const navigate = useNavigate();
  const isNew = !id || id === "new";
  const lookups = useLookups();
  const { user } = useAuth();
  const isAdmin = user && user.role === "admin";

  const [form, setForm] = useState({
    date: todayStr(),
    rates: { try: 0, eur: 0, gbp: 0 },
    tables: [],
    slot_drop: 0,
    slot_result: 0,
    cash_game_result: 0,
    notes: "",
  });
  const [report, setReport] = useState(null);
  const [loading, setLoading] = useState(false);
  const [emailOpen, setEmailOpen] = useState(false);
  const [activeTab, setActiveTab] = useState("summary");
  const [openTable, setOpenTable] = useState(null); // "AR-1" expanded
  const [summaryOpen, setSummaryOpen] = useState(false);
  const [summaryHighlight, setSummaryHighlight] = useState(null);
  const [closeGame, setCloseGame] = useState(null);

  const docToForm = useCallback((doc) => {
    const blueprint = buildTables(lookups.games, lookups.floats || {});
    const stored = {};
    (doc.tables || []).forEach((t) => { stored[`${t.game_code}-${t.table_no}`] = t; });
    return {
      date: doc.date || todayStr(),
      rates: doc.rates || { try: 0, eur: 0, gbp: 0 },
      tables: blueprint.map((b) => ({ ...b, ...(stored[`${b.game_code}-${b.table_no}`] || {}) })),
      slot_drop: Number(doc.slot_drop) || 0,
      slot_result: Number(doc.slot_result) || 0,
      cash_game_result: Number(doc.cash_game_result) || 0,
      notes: doc.notes || "",
    };
  }, [lookups]);

  useEffect(() => {
    if (!lookups) return;
    if (isNew) {
      setForm((f) => ({ ...f, tables: buildTables(lookups.games, lookups.floats || {}) }));
    } else {
      api.get(`/cashcounts/${id}`).then((r) => {
        setReport(r.data);
        setForm(docToForm(r.data));
      }).catch((err) => {
        if (err.response?.status === 404) {
          toast.error("Record not found — it may have been deleted.");
          navigate("/cash-count", { replace: true });
        } else {
          toast.error("Failed to load record");
        }
      });
    }
  }, [lookups, id, isNew, navigate, docToForm]);

  // Calc per-table results
  const tableCalcs = useMemo(() => {
    if (!lookups) return {};
    const map = {};
    form.tables.forEach((t) => {
      map[`${t.game_code}-${t.table_no}`] = tableCalc(t, lookups, form.rates);
    });
    return map;
  }, [form.tables, form.rates, lookups]);

  // Per-game aggregates (Excel parity: each table is netted INDIVIDUALLY then summed)
  // L6 = SUM(D11:W12) where each D11/F11/... = Σ over tables: max(0, fillRaw-creditRaw) per table
  const gameStats = useMemo(() => {
    if (!lookups) return [];
    return lookups.games.map((g) => {
      const tables = form.tables.filter((t) => t.game_code === g.code);
      let fill = 0, credit = 0, drop = 0, plaque = 0, diff = 0, closedTables = 0;
      tables.forEach((t) => {
        const c = tableCalcs[`${t.game_code}-${t.table_no}`];
        if (!c) return;
        // Excel parity: per-game Fill = Σ raw chip outflows (no netting per table)
        // per-game Credit = Σ raw chip inflows. Both shown independently.
        fill += (c.fillRaw || 0);
        credit += (c.creditRaw || 0);
        drop += (c.drop || 0);
        plaque += (c.plaque || 0);
        diff += (c.difference || 0);
        // Count tables that have been actively closed (close entries OR slip activity)
        if (c.hasClose || (t.slips || []).some((s) => Number(s?.amount) !== 0)) closedTables += 1;
      });
      // Result = Σ table Result = Σ (Difference + Drop) signed
      const result = diff + drop;
      const hold = drop ? (result / drop) * 100 : 0;
      return { code: g.code, name: g.name, fill, credit, drop, plaque, result, hold, difference: diff, closedTables, totalTables: tables.length };
    });
  }, [form.tables, tableCalcs, lookups]);

  const totals = useMemo(() => {
    let f = 0, c = 0, d = 0, diff = 0;
    gameStats.forEach((g) => { f += g.fill; c += g.credit; d += g.drop; diff += (g.difference || 0); });
    // Result = Σ Difference + Σ Drop (signed)
    const result = diff + d;
    const hold = d ? (result / d) * 100 : 0;
    return { f, c, d, result, hold };
  }, [gameStats]);

  const gamesRef = useRef(null);
  gamesRef.current = gameStats.map((g) => ({
    name: g.name, code: g.code, gameCode: g.code, fill: g.fill, credit: g.credit, drop: g.drop, chips: {},
  }));
  const live = useLiveCash({ id, enabled: !isNew && !!lookups, form, setForm, docToForm, gamesRef });

  const updateTable = (key, mutator) =>
    setForm((f) => {
      const arr = f.tables.map((t) => {
        if (`${t.game_code}-${t.table_no}` !== key) return t;
        return mutator(t);
      });
      return { ...f, tables: arr };
    });

  const updateDenom = (key, field, denom, val) =>
    updateTable(key, (t) => {
      // Treat null/empty as "no entry" → remove key / set scalar to null (not 0).
      // This matters for close/float_qty maps: a lingering "0" entry triggers the
      // chip-delta formula and conjures a huge phantom Fill from the admin-set float.
      const isEmpty = val == null || val === "" || val === "-";
      if (field === "cash_usd_total" || field === "cash_eur_total" || field === "cash_try_total" || field === "cash_gbp_total") {
        return { ...t, [field]: isEmpty ? null : Number(val) };
      }
      const obj = { ...(t[field] || {}) };
      if (isEmpty) {
        delete obj[denom];
      } else {
        obj[denom] = Number(val);
      }
      return { ...t, [field]: obj };
    });

  const save = async ({ auto = false } = {}) => {
    if (auto && live.connected) return;
    setLoading(true);
    try {
      const payload = {
        date: form.date, rates: form.rates, notes: form.notes,
        slot_drop: Number(form.slot_drop) || 0,
        slot_result: Number(form.slot_result) || 0,
        cash_game_result: Number(form.cash_game_result) || 0,
        tables: form.tables.map((t) => ({
          game_code: t.game_code,
          table_no: t.table_no,
          float_qty: t.float_qty || {},
          plaque: t.plaque || {},
          close: t.close || {},
          close_time: t.close_time || "",
          cash_usd: t.cash_usd || {},
          cash_eur: t.cash_eur || {},
          cash_try: t.cash_try || {},
          cash_gbp: t.cash_gbp || {},
          cash_usd_total: Number(t.cash_usd_total || 0),
          cash_eur_total: Number(t.cash_eur_total || 0),
          cash_try_total: Number(t.cash_try_total || 0),
          cash_gbp_total: Number(t.cash_gbp_total || 0),
          slips: t.slips || [],
          fill: Number(t.fill || 0),
          credit: Number(t.credit || 0),
        })),
        games: gameStats.map((g) => ({
          name: g.name, code: g.code, gameCode: g.code,
          fill: g.fill, credit: g.credit, drop: g.drop, chips: {},
        })),
      };
      const resp = isNew
        ? await api.post("/cashcounts", payload)
        : await api.put(`/cashcounts/${id}`, payload);
      setReport(resp.data);
      toast.success(auto ? "Otomatik kaydedildi" : "Saved");
      if (isNew) navigate(`/cash-count/${resp.data.id}`, { replace: true });
    } catch (e) {
      toast.error(e.response?.data?.detail || "Save failed");
    } finally { setLoading(false); }
  };

  const autosaveRef = useAutosave(save);

  const reportText = useMemo(() => {
    const L = [
      "CASH COUNT — FILL & CLOSE",
      `Date: ${form.date}`,
      `Rates For $: TL ${form.rates.try}   € ${form.rates.eur}   £ ${form.rates.gbp}`,
      "",
    ];
    gameStats.forEach((g) => {
      L.push(`${g.name.padEnd(18)}  Fill ${fmt(g.fill).padStart(10)}  Credit ${fmt(g.credit).padStart(10)}  Drop ${fmt(g.drop).padStart(10)}  Result ${fmt(g.result).padStart(10)}  Hold ${fmtPct(g.hold)}%`);
    });
    L.push("");
    L.push(`TOTAL  Fill ${fmt(totals.f)}  Credit ${fmt(totals.c)}  Drop ${fmt(totals.d)}  Result ${fmt(totals.result)}  Hold ${fmtPct(totals.hold)}%`);
    return L.join("\n");
  }, [form, totals, gameStats]);

  const copy = async () => {
    try { await navigator.clipboard.writeText(reportText); toast.success("Copied"); }
    catch { toast.error("Copy failed"); }
  };
  const mailto = () => {
    window.location.href = `mailto:?subject=${encodeURIComponent(`Cash Count - ${form.date}`)}&body=${encodeURIComponent(reportText)}`;
  };
  const exportExcel = () => {
    if (!report?.id) { toast.error("Save first"); return; }
    const token = localStorage.getItem("auth_token");
    fetch(`${API}/cashcounts/${report.id}/excel`, {
      credentials: "include",
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    }).then((r) => r.blob()).then((blob) => {
      const link = document.createElement("a");
      link.href = window.URL.createObjectURL(blob);
      link.download = `cash_count_${form.date}.pdf`;
      link.click();
    });
  };

  if (!lookups) return <div className="text-slate-500">Loading…</div>;

  return (
    <EditorsContext.Provider value={live.editors}>
    <div className="cash-form space-y-4" ref={autosaveRef}>
      <div className="flex items-center justify-between gap-4 flex-wrap">
        <div>
          <button onClick={() => navigate("/cash-count")} className="text-sm text-slate-500 hover:text-slate-900 inline-flex items-center gap-1">
            <ArrowLeft className="w-4 h-4" /> Back
          </button>
          <h1 className="text-2xl font-semibold mt-1 flex items-center gap-3">
            <Wallet className="w-6 h-6" />
            Fill &amp; Close — Cash Count
            {!isNew && (
              <span data-testid="live-status" className={`text-xs font-medium px-2 py-1 rounded-full ${live.connected ? "bg-emerald-100 text-emerald-800" : "bg-slate-200 text-slate-600"}`}>
                {live.connected ? `● Canlı · ${live.peers} PC` : "○ Bağlanıyor…"}
              </span>
            )}
          </h1>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button data-testid={TID.cashSave} onClick={save} disabled={loading} className="bg-slate-900 text-white hover:bg-slate-800">
            <Save className="w-4 h-4 mr-2" /> {isNew ? "Save" : "Update"}
          </Button>
          <Button data-testid={TID.cashCopy} onClick={copy} variant="outline"><Copy className="w-4 h-4 mr-2" /> Copy</Button>
          <Button data-testid={TID.cashMail} onClick={mailto} variant="outline"><Mail className="w-4 h-4 mr-2" /> Mailto</Button>
          <Button
            data-testid="cash-send-mail-btn"
            onClick={() => { if (!report?.id) { toast.error("Save first"); return; } setEmailOpen(true); }}
            className="bg-emerald-600 text-white hover:bg-emerald-700"
          >
            <Send className="w-4 h-4 mr-2" /> Send Mail
          </Button>
          <Button data-testid={TID.cashExcel} onClick={exportExcel} variant="outline"><FileSpreadsheet className="w-4 h-4 mr-2" /> PDF</Button>
        </div>
      </div>

      {/* === TOP STRIP (always visible) === */}
      <TopStrip form={form} setForm={setForm} totals={totals} />

      {/* === TABS for each Excel sheet === */}
      <Tabs value={activeTab} onValueChange={setActiveTab}>
        <TabsList className="flex w-full bg-slate-100 p-1 rounded-md overflow-x-auto">
          <TabsTrigger value="summary" className="text-xs px-3 data-[state=active]:bg-slate-900 data-[state=active]:text-amber-400">
            Fill &amp; Close
          </TabsTrigger>
          {lookups.games.map((g) => (
            <TabsTrigger key={g.code} value={g.code} className="text-xs px-3 data-[state=active]:bg-slate-900 data-[state=active]:text-amber-400">
              {g.code}
            </TabsTrigger>
          ))}
          <TabsTrigger value="result" className="text-xs px-3 data-[state=active]:bg-slate-900 data-[state=active]:text-amber-400">Result</TabsTrigger>
          <TabsTrigger value="hold" className="text-xs px-3 data-[state=active]:bg-slate-900 data-[state=active]:text-amber-400">Hold</TabsTrigger>
          <TabsTrigger value="tables" className="text-xs px-3 data-[state=active]:bg-slate-900 data-[state=active]:text-amber-400">Table&apos;s</TabsTrigger>
        </TabsList>

        {/* Summary */}
        <TabsContent value="summary" className="mt-4 space-y-4">
          <SummaryGrid gameStats={gameStats} open={summaryOpen} setOpen={setSummaryOpen} highlightCode={summaryHighlight} />
          <FillCreditSheet
            tables={form.tables} tableCalcs={tableCalcs} lookups={lookups}
            updateTable={updateTable} gameStats={gameStats}
            activeCode={closeGame}
            onGameClick={(code) => {
              const next = closeGame === code ? null : code;
              setCloseGame(next);
              setSummaryHighlight(next);
              if (next) setTimeout(() => document.querySelector(`[data-testid="tables-close-${next}"]`)?.scrollIntoView({ behavior: "smooth", block: "start" }), 50);
            }}
          />
          {/* Tables Close grid per game — exact replica of Excel "Roulette Tables Close" sections */}
          {lookups.games.map((g) => {
            if (g.code !== closeGame) return null;
            const gTables = form.tables.filter((t) => t.game_code === g.code);
            if (!gTables.length) return null;
            return (
              <TablesCloseSection
                onClose={() => { setCloseGame(null); setSummaryHighlight(null); }}
                key={g.code}
                game={g}
                gameTables={gTables}
                tableCalcs={tableCalcs}
                floatDenoms={lookups.float_denoms || []}
                updateTable={updateTable}
                isAdmin={isAdmin}
              />
            );
          })}
        </TabsContent>

        {/* Per-game tabs */}
        {lookups.games.map((g) => (
          <TabsContent key={g.code} value={g.code} className="mt-4">
            <GameTab
              game={g}
              tables={form.tables.filter((t) => t.game_code === g.code)}
              tableCalcs={tableCalcs}
              lookups={lookups}
              rates={form.rates}
              openTable={openTable}
              setOpenTable={setOpenTable}
              updateTable={updateTable}
              updateDenom={updateDenom}
              gameStat={gameStats.find((s) => s.code === g.code)}
            />
          </TabsContent>
        ))}

        {/* Result */}
        <TabsContent value="result" className="mt-4">
          <ResultPanel gameStats={gameStats} totals={totals} rates={form.rates} tables={form.tables} tableCalcs={tableCalcs} lookups={lookups} slotDrop={form.slot_drop} slotResult={form.slot_result} cashGameResult={form.cash_game_result} onSlotDrop={(v) => setForm((f) => ({ ...f, slot_drop: v }))} onSlotResult={(v) => setForm((f) => ({ ...f, slot_result: v }))} onCashGameResult={(v) => setForm((f) => ({ ...f, cash_game_result: v }))} />
        </TabsContent>

        {/* Hold per-table */}
        <TabsContent value="hold" className="mt-4">
          <HoldPanel lookups={lookups} tables={form.tables} tableCalcs={tableCalcs} />
        </TabsContent>

        {/* Table's — status matrix */}
        <TabsContent value="tables" className="mt-4">
          <TablesStatusPanel lookups={lookups} tables={form.tables} tableCalcs={tableCalcs} />
        </TabsContent>
      </Tabs>

      <SendEmailDialog
        open={emailOpen}
        onOpenChange={setEmailOpen}
        defaultSubject={`Cash Count - ${form.date}`}
        defaultBody={reportText}
        kind="cashcount"
        recordId={report?.id}
      />
    </div>
    </EditorsContext.Provider>
  );
}

function TopStrip({ form, setForm, totals }) {
  return (
    <div className="border-2 border-slate-900 bg-white">
      <div className="grid grid-cols-[120px_1fr_130px_130px_130px_130px_130px] text-xs">
        <Hdr>Date</Hdr>
        <Hdr center>Rates For $</Hdr>
        <Hdr center className="!bg-red-700">Total Fill</Hdr>
        <Hdr center className="!bg-emerald-700">Total Credit</Hdr>
        <Hdr center className="!bg-sky-700">Total Drop</Hdr>
        <Hdr center>Total Result</Hdr>
        <Hdr center>Total Hold</Hdr>

        <Cell>
          <Input type="date" value={form.date}
            onChange={(e) => setForm((f) => ({ ...f, date: e.target.value }))}
            className="h-8 border-none p-1 text-xs font-mono" data-testid={TID.cashDate} />
        </Cell>
        <Cell>
          <div className="grid grid-cols-3 gap-2">
            <RateInput label="TL" value={form.rates.try} onChange={(v) => setForm((f) => ({ ...f, rates: { ...f.rates, try: v } }))} />
            <RateInput label="€" value={form.rates.eur} onChange={(v) => setForm((f) => ({ ...f, rates: { ...f.rates, eur: v } }))} />
            <RateInput label="£" value={form.rates.gbp} onChange={(v) => setForm((f) => ({ ...f, rates: { ...f.rates, gbp: v } }))} />
          </div>
        </Cell>
        <Cell num className="text-red-700 font-bold">${fmt(totals.f)}</Cell>
        <Cell num className="text-emerald-700 font-bold">${fmt(totals.c)}</Cell>
        <Cell num className="text-sky-700 font-bold">${fmt(totals.d)}</Cell>
        <Cell num strong>${fmt(totals.result)}</Cell>
        <Cell num strong>{fmtPct(totals.hold)}%</Cell>
      </div>
    </div>
  );
}

function SummaryGrid({ gameStats, open, setOpen, highlightCode }) {
  const highlightRef = useRef(null);
  useEffect(() => {
    if (open && highlightCode && highlightRef.current) {
      highlightRef.current.scrollIntoView({ behavior: "smooth", block: "nearest", inline: "center" });
    }
  }, [open, highlightCode]);
  return (
    <div className="space-y-1">
      <button type="button" onClick={() => setOpen(!open)}
        className="w-full bg-slate-900 hover:bg-slate-800 text-amber-400 px-3 py-1.5 text-center font-semibold text-sm tracking-wider flex items-center justify-center gap-2 transition-colors"
        data-testid="summary-grid-toggle">
        <span className={`inline-block transition-transform ${open ? "rotate-90" : ""}`}>▶</span>
        Per-Game Summary (Fill / Credit / Drop / Result / Hold)
        <span className="text-xs font-normal text-amber-200/80">{open ? "(gizle)" : "(göster)"}</span>
      </button>
      {open && (
        <div className="border-2 border-slate-900 bg-white overflow-x-auto">
          <table className="w-full text-xs">
            <thead>
              <tr className="bg-slate-100">
                <th className="px-2 py-2 text-left border-r border-slate-300 w-20"></th>
                {gameStats.map((g) => (
                  <th key={g.code}
                    ref={g.code === highlightCode ? highlightRef : null}
                    className={`px-2 py-2 border-r border-slate-300 text-center font-semibold text-slate-900 ${g.code === highlightCode ? "bg-amber-200" : ""}`}>
                    {g.name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {[
                { key: "fill", label: "Fill", color: "text-red-700" },
                { key: "credit", label: "Credit", color: "text-emerald-700" },
                { key: "drop", label: "Drop", color: "text-sky-700" },
                { key: "result", label: "Result", strong: true },
                { key: "hold", label: "Hold", fmt: (v) => fmtPct(v) + "%" },
              ].map((row) => (
                <tr key={row.key} className="border-t border-slate-300">
                  <td className={`px-2 py-1.5 font-semibold border-r border-slate-300 ${row.color || ""}`}>{row.label}</td>
                  {gameStats.map((g) => (
                    <td key={g.code} className={`px-2 py-1.5 text-right tabular-nums border-r border-slate-200 ${row.strong ? "font-bold" : ""} ${g.code === highlightCode ? "bg-amber-100" : ""}`}>
                      {row.fmt ? row.fmt(g[row.key]) : "$" + fmt(g[row.key])}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function FillCreditSheet({ tables, tableCalcs, lookups, updateTable, gameStats = [], onGameClick, activeCode }) {
  const SLIP_COUNT = 13;
  const [open, setOpen] = useState(false);  // collapsed by default
  const [hideEmpty, setHideEmpty] = useState(false);  // show all by default; user toggles to focus on active tables
  const [filterGame, setFilterGame] = useState("ALL");
  // Click a game name to scroll to that game's Tables Close section
  const jumpToGame = (gameCode) => {
    onGameClick && onGameClick(gameCode);
  };
  // Resolve game code from its display name (Roulette → AR, Russian Poker → RP, etc.)
  const codeFor = (name) => (lookups.games || []).find((g) => g.name === name)?.code;
  const statsFor = (code) => gameStats.find((g) => g.code === code) || { closedTables: 0, totalTables: 0 };
  const GameLink = ({ name }) => {
    const code = codeFor(name);
    const s = statsFor(code);
    const badge = s.closedTables > 0;
    return (
      <button type="button" onClick={(e) => { e.stopPropagation(); jumpToGame(code); }}
        className={`${activeCode === code ? "bg-amber-300 ring-2 ring-red-500" : "bg-sky-100"} border border-slate-300 py-1 w-full hover:bg-sky-200 hover:text-red-900 transition-colors cursor-pointer focus:outline-none flex items-center justify-center gap-2`}
        data-testid={`jump-to-${code}`}>
        <span>{name}</span>
        {badge && (
          <span className="text-[10px] bg-emerald-600 text-white px-1.5 py-0.5 rounded-full font-bold tabular-nums">
            {s.closedTables}/{s.totalTables}
          </span>
        )}
      </button>
    );
  };
  // Game color separator for visual grouping (matches Excel red lines between games)
  return (
    <div className="space-y-1">
      {/* Game banner row 1: 5 games (clickable — jumps to Tables Close section). Always visible. */}
      <div className="grid grid-cols-5 text-sm font-bold text-red-700 text-center">
        <GameLink name="Roulette" />
        <GameLink name="Black Jack" />
        <GameLink name="Carabian Poker" />
        <GameLink name="Craps" />
        <GameLink name="Double Pay" />
      </div>
      {/* Game banner row 2: 5 games */}
      <div className="grid grid-cols-5 text-sm font-bold text-red-700 text-center">
        <GameLink name="Punto Banco" />
        <GameLink name="Russian Poker" />
        <GameLink name="Super Poker" />
        <GameLink name="Trio Poker" />
        <GameLink name="Ultra Texas Holdem" />
      </div>

      {/* Banner like Excel — clickable toggle */}
      <button type="button" onClick={() => setOpen((o) => !o)}
        className="w-full bg-red-700 hover:bg-red-800 text-white px-3 py-1.5 text-center font-semibold text-sm tracking-wider flex items-center justify-center gap-2 transition-colors"
        data-testid="fill-credit-sheet-toggle">
        <span className={`inline-block transition-transform ${open ? "rotate-90" : ""}`}>▶</span>
        Fill &amp; Credit Sheet
        <span className="text-xs font-normal text-red-200">{open ? "(gizle)" : "(göster)"}</span>
      </button>

      {open && (
        <>
          {/* Filter bar — simplify the wide grid */}
          <div className="flex flex-wrap items-center gap-3 bg-slate-50 border border-slate-300 px-3 py-2 text-xs">
            <label className="flex items-center gap-1.5 cursor-pointer select-none">
              <input type="checkbox" checked={hideEmpty}
                onChange={(e) => setHideEmpty(e.target.checked)}
                className="accent-red-600" data-testid="hide-empty-toggle" />
              <span className="font-semibold">Sadece slip girilmiş masaları göster</span>
            </label>
            <div className="flex items-center gap-1.5">
              <span className="font-semibold">Oyun filtresi:</span>
              <select value={filterGame} onChange={(e) => setFilterGame(e.target.value)}
                className="border border-slate-300 rounded px-2 py-0.5 bg-white text-xs"
                data-testid="game-filter">
                <option value="ALL">Tümü</option>
                {(lookups.games || []).map((g) => (
                  <option key={g.code} value={g.code}>{g.name}</option>
                ))}
              </select>
            </div>
            <div className="ml-auto text-slate-600">
              {(() => {
                const visible = (lookups.games || [])
                  .filter((g) => filterGame === "ALL" || g.code === filterGame)
                  .flatMap((g) => tables.filter((t) => t.game_code === g.code))
                  .filter((t) => !hideEmpty || (t.slips || []).some((s) => Number(s?.amount) !== 0));
                return `${visible.length} masa görünüyor`;
              })()}
            </div>
          </div>

      {/* Wide table — explicit min-width so columns don't collapse under sticky-left */}
      <div className="overflow-x-auto border-2 border-slate-900 bg-white">
        <table className="text-xs border-collapse" style={{ minWidth: "3200px", width: "max-content" }}>
          <thead>
            <tr className="bg-slate-100 sticky top-0 z-10">
              <th className="px-2 py-2 border border-slate-300 text-red-700 font-bold sticky left-0 bg-slate-100 z-20 w-[100px]">Total Fill</th>
              <th className="px-2 py-2 border-2 border-r-slate-700 border-slate-300 text-emerald-700 font-bold sticky left-[100px] bg-slate-100 z-20 w-[120px]">Table&apos;s</th>
              {Array.from({ length: SLIP_COUNT }, (_, i) => (
                <SlipHeaderGroup key={i} idx={i + 1} />
              ))}
              <th className="px-2 py-1 border-l-2 border-l-slate-700 border-slate-300 text-emerald-700 font-bold bg-slate-100 w-[90px]">Total Credit</th>
            </tr>
          </thead>
          <tbody>
            {(lookups.games || [])
              .filter((g) => filterGame === "ALL" || g.code === filterGame)
              .map((game) => {
                const gameTables = tables
                  .filter((t) => t.game_code === game.code)
                  .filter((t) => !hideEmpty || (t.slips || []).some((s) => Number(s?.amount) !== 0));
                if (!gameTables.length) return null;
                return (
                  <RowGroupForGame key={game.code} game={game} gameTables={gameTables}
                    tableCalcs={tableCalcs} SLIP_COUNT={SLIP_COUNT} updateTable={updateTable} />
                );
              })}
          </tbody>
        </table>
      </div>
        </>
      )}
    </div>
  );
}

function SlipHeaderGroup({ idx }) {
  // Alternating tint for visual grouping (odd slips = amber, even slips = sky)
  const isOdd = idx % 2 === 1;
  const groupBg = isOdd ? "bg-amber-50" : "bg-sky-50";
  return (
    <>
      <th className={`px-1 py-1 border border-slate-300 ${groupBg} text-slate-700 font-bold border-l-2 border-l-slate-700 w-[80px] whitespace-nowrap`}>{idx} - Amount</th>
      <th className={`px-1 py-1 border border-slate-300 ${groupBg} text-slate-700 w-[80px] whitespace-nowrap`}>Slip Number</th>
      <th className={`px-1 py-1 border border-slate-300 ${groupBg} text-slate-700 w-[60px]`}>Time</th>
    </>
  );
}

function RowGroupForGame({ game, gameTables, tableCalcs, SLIP_COUNT, updateTable }) {
  return (
    <>
      {gameTables.map((t) => {
        const key = `${t.game_code}-${t.table_no}`;
        const calc = tableCalcs[key] || { fill: 0, credit: 0 };
        const slips = t.slips || [];
        const updateSlip = (idx, field, val) =>
          updateTable(key, (tt) => {
            const arr = [...(tt.slips || [])];
            // Ensure array length
            while (arr.length <= idx) arr.push({ amount: 0, slip_number: "", time: "" });
            arr[idx] = { ...arr[idx], [field]: field === "amount" ? Number(val) || 0 : val };
            return { ...tt, slips: arr };
          });
        return (
          <tr key={key} data-cash-sheet={key} className="border-b border-slate-200 hover:bg-amber-50/30">
            <td className="px-2 py-1 border border-slate-300 text-right tabular-nums font-semibold sticky left-0 bg-white z-10">
              ${fmt(calc.fill)}
            </td>
            <td className="px-2 py-1 border-2 border-r-slate-700 border-slate-300 whitespace-nowrap text-slate-700 sticky left-[100px] bg-white z-10">
              {game.name} - {t.table_no}
              <EditingBadge tkey={key} />
            </td>
            {Array.from({ length: SLIP_COUNT }, (_, i) => {
              const s = slips[i] || { amount: 0, slip_number: "", time: "" };
              return (
                <SlipCells key={i} slip={s} slipIdx={i + 1} onChange={(field, val) => updateSlip(i, field, val)} />
              );
            })}
            <td className="px-2 py-1 border-l-2 border-l-slate-700 border border-slate-300 text-right tabular-nums font-semibold text-emerald-700">
              ${fmt(calc.credit)}
            </td>
          </tr>
        );
      })}
      {/* Red separator like Excel */}
      <tr><td colSpan={3 + SLIP_COUNT * 3} className="h-0.5 bg-red-700 p-0"></td></tr>
    </>
  );
}

function SlipCells({ slip, slipIdx = 1, onChange }) {
  const amt = Number(slip.amount || 0);
  const isOdd = slipIdx % 2 === 1;
  // Slight tint matches header alternating colors for visual column groups
  const groupBg = isOdd ? "bg-amber-50/30" : "bg-sky-50/30";
  return (
    <>
      <td className={`border border-slate-300 border-l-2 border-l-slate-700 p-0 ${groupBg}`}>
        <NumInput
          value={slip.amount || ""}
          onChange={(v) => onChange("amount", v)}
          className={`w-full h-7 px-1 text-right tabular-nums text-xs focus:bg-amber-100 outline-none bg-transparent ${amt > 0 ? "text-red-700" : amt < 0 ? "text-emerald-700" : ""}`}
          placeholder="0"
        />
      </td>
      <td className={`border border-slate-300 p-0 ${groupBg}`}>
        <input
          type="text"
          value={slip.slip_number || ""}
          onChange={(e) => onChange("slip_number", e.target.value)}
          className="w-full h-7 px-1 text-center text-xs focus:bg-amber-100 outline-none text-slate-500 bg-transparent"
          placeholder="-"
        />
      </td>
      <td className={`border border-slate-300 p-0 ${groupBg}`}>
        <input
          type="time"
          value={slip.time || ""}
          onChange={(e) => onChange("time", e.target.value)}
          className="w-full h-6 px-0.5 text-center text-[9px] focus:bg-amber-100 outline-none bg-transparent"
        />
      </td>
    </>
  );
}


// ===== Tables Close — exact replica of Excel "{game} Tables Close" grid =====
// Shows ALL tables of a game side-by-side, each with Quantity | Denom | Close columns.
// Formulas:
//   Float    = Σ (Quantity × Denom)            (chip starting inventory value)
//   CloseVal = Σ (Close × Denom)               (chips remaining at end of shift)
//   Fill     = Σ positive slip amounts
//   Credit   = Σ |negative slip amounts|
//   Difference = (CloseVal + Credit) − (Float + Fill)   — 0 when nothing entered (Excel IF guard)
function TablesCloseSection({ game, gameTables, tableCalcs, floatDenoms, updateTable, isAdmin = false, onClose }) {
  // Pagination: show 6 tables per row band (user-requested 6-column layout)
  const PER_ROW = 6;
  const bands = [];
  for (let i = 0; i < gameTables.length; i += PER_ROW) {
    bands.push(gameTables.slice(i, i + PER_ROW));
  }

  const updateClose = (key, denom, val) =>
    updateTable(key, (t) => {
      const obj = { ...(t.close || {}) };
      // Empty input → remove (denom not entered). Explicit "0" → keep as 0 (chip fully removed).
      if (val === "" || val === null || val === undefined) {
        delete obj[denom];
      } else {
        obj[denom] = Number(val);
      }
      return { ...t, close: obj };
    });
  const updateCloseTime = (key, val) =>
    updateTable(key, (t) => ({ ...t, close_time: val }));
  // ADMIN ONLY — change starting Float chip quantity for a denom on a specific table
  const updateFloatQty = (key, denom, val) =>
    updateTable(key, (t) => {
      const obj = { ...(t.float_qty || {}) };
      if (val === "" || val === null || val === undefined) delete obj[denom];
      else obj[denom] = Number(val);
      return { ...t, float_qty: obj };
    });

  // Arrow key navigation between Close inputs (Excel-like)
  // ↑↓ = previous/next denom in same table (column); ←→ = previous/next table same denom (row)
  // Tab/Enter = ↓ shortcut
  const handleCloseArrowNav = (e, gameCode, tableNo, denom) => {
    const { key } = e;
    if (!["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Enter"].includes(key)) return;
    e.preventDefault();
    const gTables = gameTables;  // tables of the current game
    const denomIdx = floatDenoms.indexOf(denom);
    const tableIdx = gTables.findIndex((tt) => tt.table_no === tableNo);
    let nextDenom = denom, nextTable = tableNo;
    if (key === "ArrowUp" && denomIdx > 0) nextDenom = floatDenoms[denomIdx - 1];
    else if ((key === "ArrowDown" || key === "Enter") && denomIdx < floatDenoms.length - 1) nextDenom = floatDenoms[denomIdx + 1];
    else if (key === "ArrowLeft" && tableIdx > 0) nextTable = gTables[tableIdx - 1].table_no;
    else if (key === "ArrowRight" && tableIdx < gTables.length - 1) nextTable = gTables[tableIdx + 1].table_no;
    else return;
    const sel = `[data-testid="close-${gameCode}-${nextTable}-${nextDenom}"]`;
    const el = document.querySelector(sel);
    if (el) { el.focus(); el.select && el.select(); }
  };

  return (
    <div className="space-y-3" data-testid={`tables-close-${game.code}`}>
      <div className="text-center font-serif italic text-orange-600 text-2xl py-1 relative">
        {game.name} Tables Close
        <button type="button" onClick={onClose} data-testid={`tables-close-hide-${game.code}`}
          className="absolute right-0 top-1/2 -translate-y-1/2 not-italic font-sans text-xs border border-slate-300 rounded px-2 py-1 text-slate-600 hover:bg-slate-100">
          Gizle ✕
        </button>
      </div>
      {bands.map((band, bandIdx) => (
        <div key={bandIdx} className="overflow-x-auto border-2 border-slate-900 bg-white">
          <table className="text-xs border-collapse w-full">
            {/* Table title banners */}
            <thead>
              <tr>
                {band.map((t, i) => (
                  <th key={t.table_no} colSpan={3}
                    className={`border-2 border-slate-900 py-1 font-bold text-sm ${i % 2 === 0 ? "bg-purple-200 text-slate-900" : "bg-amber-400 text-slate-900"}`}>
                    {game.name} - {t.table_no}
                    <EditingBadge tkey={`${t.game_code}-${t.table_no}`} />
                  </th>
                ))}
              </tr>
              {/* Time row */}
              <tr>
                {band.map((t) => {
                  const key = `${t.game_code}-${t.table_no}`;
                  return (
                    <Fragment key={key}>
                      <th className="border border-slate-400 bg-slate-100 text-slate-700 px-1 py-0.5 font-bold w-[50px]">Time</th>
                      <th className="border border-slate-400 bg-white p-0" colSpan={2}>
                        <input type="time" value={t.close_time || ""}
                          onChange={(e) => updateCloseTime(key, e.target.value)}
                          className="w-full h-7 px-1 text-center text-xs font-semibold outline-none focus:bg-amber-50"
                          data-testid={`close-time-${key}`} />
                      </th>
                    </Fragment>
                  );
                })}
              </tr>
              {/* Column headers */}
              <tr>
                {band.map((t) => (
                  <Fragment key={t.table_no}>
                    <th className="border border-slate-400 bg-slate-100 text-slate-700 px-1 py-0.5">Quantity</th>
                    <th className="border border-slate-400 bg-slate-100 text-slate-700 px-1 py-0.5">Denom</th>
                    <th className="border border-slate-400 bg-slate-100 text-slate-700 px-1 py-0.5">Close</th>
                  </Fragment>
                ))}
              </tr>
            </thead>
            <tbody>
              {/* Denom rows */}
              {floatDenoms.map((d) => (
                <tr key={d}>
                  {band.map((t) => {
                    const key = `${t.game_code}-${t.table_no}`;
                    const qty = Number(t.float_qty?.[d] || 0);
                    const close = Number(t.close?.[d] || 0);
                    return (
                      <Fragment key={key}>
                        <td className={`border border-slate-300 text-right tabular-nums px-2 py-0.5 ${isAdmin ? "bg-amber-50/60 p-0" : "bg-slate-50 text-slate-700"}`}>
                          {isAdmin ? (
                            <NumInput
                              value={(t.float_qty && (String(d) in t.float_qty)) ? t.float_qty[String(d)] : ""}
                              placeholder="0"
                              onChange={(v) => updateFloatQty(key, d, v)}
                              className="w-full h-6 text-right tabular-nums text-[10px] px-1 outline-none focus:bg-amber-100 bg-transparent"
                              data-testid={`floatqty-${key}-${d}`}
                              title="Sadece adminler düzenleyebilir" />
                          ) : (
                            <span>{Number(qty || 0).toLocaleString("tr-TR")}</span>
                          )}
                        </td>
                        <td className="border border-slate-300 text-center px-1 py-0.5 text-slate-700">
                          ${d.toLocaleString("tr-TR")}
                        </td>
                        <td className="border border-slate-300 p-0">
                          <NumInput
                            value={(t.close && (String(d) in t.close)) ? t.close[String(d)] : ""}
                            placeholder="—"
                            onChange={(v) => updateClose(key, d, v)}
                            onKeyDown={(e) => handleCloseArrowNav(e, t.game_code, t.table_no, d)}
                            className="w-full h-7 text-right tabular-nums text-xs px-1 outline-none focus:bg-amber-50"
                            data-testid={`close-${key}-${d}`}
                            data-nav-game={t.game_code}
                            data-nav-table={t.table_no}
                            data-nav-denom={d} />
                        </td>
                      </Fragment>
                    );
                  })}
                </tr>
              ))}
              {/* Float row — totals */}
              <tr className="bg-yellow-100 font-bold">
                {band.map((t) => {
                  const floatVal = floatDenoms.reduce((s, d) => s + Number(t.float_qty?.[d] || 0) * d, 0);
                  const closeVal = floatDenoms.reduce((s, d) => s + Number(t.close?.[d] || 0) * d, 0);
                  return (
                    <Fragment key={t.table_no}>
                      <td className="border-2 border-slate-900 text-right tabular-nums px-1 whitespace-nowrap">${fmt0(floatVal)}</td>
                      <td className="border-2 border-slate-900 text-center">Float</td>
                      <td className="border-2 border-slate-900 text-right tabular-nums px-1 whitespace-nowrap">
                        $ {closeVal ? fmt0(closeVal) : "-"}
                      </td>
                    </Fragment>
                  );
                })}
              </tr>
              {/* Fill row — RAW chip decreases (Excel C132: Σ chip qty decreases × denom, NO slips) */}
              <tr>
                {band.map((t) => {
                  const calc = tableCalcs[`${t.game_code}-${t.table_no}`] || {};
                  const fillVal = Number(calc.tablesCloseFill || 0);
                  return (
                    <Fragment key={t.table_no}>
                      <td className="border border-slate-400 bg-red-50 text-center font-bold text-red-700" colSpan={2}>Fill</td>
                      <td className={`border border-slate-400 text-right tabular-nums px-1 font-semibold ${fillVal > 0 ? "text-red-700" : ""}`}
                        data-testid={`fill-${t.game_code}-${t.table_no}`}>
                        ${fmt0(fillVal)}
                      </td>
                    </Fragment>
                  );
                })}
              </tr>
              {/* Credit row — RAW chip increases (Excel C133: Σ chip qty increases × denom, NO slips) */}
              <tr>
                {band.map((t) => {
                  const calc = tableCalcs[`${t.game_code}-${t.table_no}`] || {};
                  const creditVal = Number(calc.tablesCloseCredit || 0);
                  return (
                    <Fragment key={t.table_no}>
                      <td className="border border-slate-400 bg-emerald-50 text-center font-bold text-emerald-700" colSpan={2}>Credit</td>
                      <td className="border border-slate-400 text-right tabular-nums px-1 font-semibold"
                        data-testid={`credit-${t.game_code}-${t.table_no}`}>
                        ${fmt0(creditVal)}
                      </td>
                    </Fragment>
                  );
                })}
              </tr>
              {/* Difference row — Excel C134 = Σ per-denom delta for entered denoms (NO slips) */}
              <tr className="bg-yellow-100">
                {band.map((t) => {
                  const calc = tableCalcs[`${t.game_code}-${t.table_no}`] || {};
                  const diff = Number(calc.tablesCloseDifference || 0);
                  const color = diff > 0 ? "text-emerald-700" : diff < 0 ? "text-red-700" : "text-slate-900";
                  return (
                    <Fragment key={t.table_no}>
                      <td className="border-2 border-slate-900 text-center font-bold" colSpan={2}>Difference</td>
                      <td className={`border-2 border-slate-900 text-right tabular-nums px-1 font-bold ${color}`}
                        data-testid={`difference-${t.game_code}-${t.table_no}`}>
                        ${fmt0(diff)}
                      </td>
                    </Fragment>
                  );
                })}
              </tr>
            </tbody>
          </table>
        </div>
      ))}
    </div>
  );
}


function GameTab({ game, tables, tableCalcs, lookups, rates, openTable, setOpenTable, updateTable, updateDenom, gameStat }) {
  return (
    <div className="space-y-4">
      {/* === Per-game + Casino totals header strip (Excel "Total Roulette Fill" etc.) === */}
      <div className="grid grid-cols-[1fr_auto_1fr] gap-4 items-center">
        {/* Left: per-game totals */}
        <div className="grid grid-cols-5 border-2 border-slate-900 text-xs">
          <Hdr center className="!bg-red-700">Total {game.name} Fill</Hdr>
          <Hdr center className="!bg-emerald-700">Total {game.name} Credit</Hdr>
          <Hdr center className="!bg-orange-100 !text-slate-900">{game.name} Total Drop</Hdr>
          <Hdr center className="!bg-orange-100 !text-slate-900">{game.name} Total Result</Hdr>
          <Hdr center className="!bg-pink-100 !text-purple-900">Hold</Hdr>
          <Cell num strong className="text-red-700">${fmt(gameStat?.fill)}</Cell>
          <Cell num strong>${fmt(gameStat?.credit)}</Cell>
          <Cell num strong className="text-sky-700">${fmt(gameStat?.drop)}</Cell>
          <Cell num strong>${fmt(gameStat?.result)}</Cell>
          <Cell num strong className="!bg-pink-50">{fmtPct(gameStat?.hold)}%</Cell>
        </div>
        {/* Casino logo placeholder */}
        <div className="text-amber-600 font-serif italic text-center px-4">
          <div className="text-xs uppercase tracking-widest">CCTV</div>
          <div className="text-xl font-bold">NEXUS</div>
        </div>
        {/* Right: casino-wide totals (passed as props) */}
        <CasinoTotalsSlim />
      </div>

      {/* === Each table as a mini Excel Cash Count Sheet (always visible) === */}
      <div className="space-y-5">
        {tables.map((t) => {
          const key = `${t.game_code}-${t.table_no}`;
          const calc = tableCalcs[key] || {};
          return (
            <TableSheet
              key={key} game={game} table={t} tableKey={key} calc={calc}
              lookups={lookups} updateTable={updateTable} updateDenom={updateDenom}
            />
          );
        })}
      </div>
    </div>
  );
}

function CasinoTotalsSlim() {
  // Reads totals from parent via context-less prop drilling shortcut: use DOM-less duplicate via window not allowed.
  // Render placeholder grid that matches Excel header. Actual values are in top strip already.
  return (
    <div className="grid grid-cols-3 border-2 border-slate-900 text-xs">
      <Hdr center className="!bg-red-700">Total Casino Fill</Hdr>
      <Hdr center className="!bg-emerald-700">Total Casino Credit</Hdr>
      <Hdr center className="!bg-orange-100 !text-slate-900">Casino Total Drop</Hdr>
      <Cell className="text-[10px] text-slate-400 text-center py-2 italic" >see top strip</Cell>
      <Cell className="text-[10px] text-slate-400 text-center py-2 italic" >see top strip</Cell>
      <Cell className="text-[10px] text-slate-400 text-center py-2 italic" >see top strip</Cell>
    </div>
  );
}

function TableSheet({ game, table, tableKey, calc, lookups, updateTable, updateDenom }) {
  // Slips quick edit
  const slips = table.slips || [];
  const addSlip = () =>
    updateTable(tableKey, (t) => ({ ...t, slips: [...(t.slips || []), { amount: 0, slip_number: "", time: "" }] }));
  const updateSlip = (idx, field, val) =>
    updateTable(tableKey, (t) => {
      const arr = [...(t.slips || [])];
      arr[idx] = { ...arr[idx], [field]: field === "amount" ? Number(val) || 0 : val };
      return { ...t, slips: arr };
    });
  const removeSlip = (idx) =>
    updateTable(tableKey, (t) => ({ ...t, slips: (t.slips || []).filter((_, i) => i !== idx) }));

  // Build aligned rows of denominations (max length = 11)
  const pd = lookups.plaque_denoms || [];
  const ud = lookups.cash_usd_denoms || [];
  const ed = lookups.cash_eur_denoms || [];
  const td = lookups.cash_try_denoms || [];
  const gd = lookups.cash_gbp_denoms || [];
  const maxLen = Math.max(pd.length, ud.length, ed.length, td.length, gd.length);

  return (
    <div className="border-2 border-slate-900 bg-white" data-cash-sheet={`${game.code}-${table.table_no}`}>
      {/* Sheet title */}
      <div className="text-center py-2 text-base font-semibold border-b-2 border-slate-900">
        {game.name} - {table.table_no} - Cash Count Sheet
        <EditingBadge tkey={tableKey} />
      </div>

      {/* Header: Fill | Credit | Difference | Drop | Result | Hold */}
      <div className="grid grid-cols-6 text-center text-sm font-bold border-b border-slate-900">
        <div className="bg-red-700 text-white py-1.5 border-r border-slate-900">Fill</div>
        <div className="bg-emerald-700 text-white py-1.5 border-r border-slate-900">Credit</div>
        <div className="bg-white py-1.5 border-r border-slate-900">Difference</div>
        <div className="bg-orange-50 py-1.5 border-r border-slate-900">Drop</div>
        <div className="bg-orange-50 py-1.5 border-r border-slate-900">Result</div>
        <div className="bg-purple-100 text-purple-900 py-1.5">Hold</div>
      </div>
      <div className="grid grid-cols-6 text-center text-lg font-bold border-b-2 border-slate-900 tabular-nums">
        <div className="py-2 border-r border-slate-300 text-red-700">${fmt(calc.fill)}</div>
        <div className="py-2 border-r border-slate-300 text-emerald-700">${fmt(calc.credit)}</div>
        <div className="py-2 border-r border-slate-300">${fmt(calc.difference)}</div>
        <div className="py-2 border-r border-slate-300 text-sky-700">${fmt(calc.drop)}</div>
        <div className="py-2 border-r border-slate-300">${fmt(calc.result)}</div>
        <div className={`py-2 ${calc.hold > 0 ? "" : "text-slate-700"}`}>{fmtPct(calc.hold)}%</div>
      </div>

      {/* Denomination grid: Plaque | $ | € | ₺ | £  side-by-side */}
      <div className="grid grid-cols-[2fr_2fr_2fr_2fr_2fr] border-b border-slate-900">
        <CurrencyHeader>Plaque</CurrencyHeader>
        <CurrencyHeader>$</CurrencyHeader>
        <CurrencyHeader>€</CurrencyHeader>
        <CurrencyHeader>₺</CurrencyHeader>
        <CurrencyHeader>£</CurrencyHeader>
      </div>
      <div className="grid grid-cols-[2fr_2fr_2fr_2fr_2fr]">
        <DenomColumn denoms={pd} fmtDenom={(d) => d.toLocaleString("tr-TR")} currency="plaque"
          values={table.plaque} onChange={(d, v) => updateDenom(tableKey, "plaque", d, v)} rows={maxLen}
          gameCode={game.code} tableNo={table.table_no} />
        <DenomColumn denoms={ud} fmtDenom={(d) => `$ ${d}`} currency="usd"
          values={table.cash_usd} onChange={(d, v) => updateDenom(tableKey, "cash_usd", d, v)} rows={maxLen}
          gameCode={game.code} tableNo={table.table_no} />
        <DenomColumn denoms={ed} fmtDenom={(d) => `€ ${d}`} currency="eur"
          values={table.cash_eur} onChange={(d, v) => updateDenom(tableKey, "cash_eur", d, v)} rows={maxLen}
          gameCode={game.code} tableNo={table.table_no} />
        <DenomColumn denoms={td} fmtDenom={(d) => `${d} TL`} currency="try"
          values={table.cash_try} onChange={(d, v) => updateDenom(tableKey, "cash_try", d, v)} rows={maxLen}
          gameCode={game.code} tableNo={table.table_no} />
        <DenomColumn denoms={gd} fmtDenom={(d) => `£ ${d}`} currency="gbp"
          values={table.cash_gbp} onChange={(d, v) => updateDenom(tableKey, "cash_gbp", d, v)} rows={maxLen}
          gameCode={game.code} tableNo={table.table_no} />
      </div>

      {/* Machine totals row — operator enters DIRECT cash total per currency (machine reading)
         When entered (>0) this overrides the per-denom sum for Drop calculation. */}
      <div className="grid grid-cols-[2fr_2fr_2fr_2fr_2fr] bg-sky-100 border-y-2 border-slate-900 text-center text-sm font-bold" data-machine-total-row>
        <div className="py-2 border-r border-slate-900 text-slate-500">—</div>
        <div className="py-2 border-r border-slate-900 p-0">
          <NumInput placeholder={`$${fmt(calc.usd)}`}
            value={table.cash_usd_total || ""}
            onChange={(v) => updateDenom(tableKey, "cash_usd_total", "_", v)}
            className="w-full text-center font-bold outline-none bg-transparent focus:bg-amber-50"
            data-testid={`cash-total-${game.code}-${table.table_no}-usd`} />
        </div>
        <div className="py-2 border-r border-slate-900 p-0">
          <NumInput placeholder={`€${fmt(calc.eurRaw)}`}
            value={table.cash_eur_total || ""}
            onChange={(v) => updateDenom(tableKey, "cash_eur_total", "_", v)}
            className="w-full text-center font-bold outline-none bg-transparent focus:bg-amber-50"
            data-testid={`cash-total-${game.code}-${table.table_no}-eur`} />
        </div>
        <div className="py-2 border-r border-slate-900 p-0">
          <NumInput placeholder={`${fmt(calc.tryRaw)} TL`}
            value={table.cash_try_total || ""}
            onChange={(v) => updateDenom(tableKey, "cash_try_total", "_", v)}
            className="w-full text-center font-bold outline-none bg-transparent focus:bg-amber-50"
            data-testid={`cash-total-${game.code}-${table.table_no}-try`} />
        </div>
        <div className="py-2 p-0">
          <NumInput placeholder={`£${fmt(calc.gbpRaw)}`}
            value={table.cash_gbp_total || ""}
            onChange={(v) => updateDenom(tableKey, "cash_gbp_total", "_", v)}
            className="w-full text-center font-bold outline-none bg-transparent focus:bg-amber-50"
            data-testid={`cash-total-${game.code}-${table.table_no}-gbp`} />
        </div>
      </div>

      {/* Total row — converted to $ */}
      <div className="grid grid-cols-[2fr_2fr_2fr_2fr_2fr_1fr] text-center text-sm font-bold bg-pink-50">
        <div className="py-2 border-r border-slate-900 text-red-700">$ {fmt(calc.plaque)}</div>
        <div className="py-2 border-r border-slate-900 text-red-700">$ {fmt(calc.usd)}</div>
        <div className="py-2 border-r border-slate-900 text-red-700">$ {fmt(calc.eurUsd)}</div>
        <div className="py-2 border-r border-slate-900 text-red-700">$ {fmt(calc.tryUsd)}</div>
        <div className="py-2 border-r border-slate-900 text-red-700">$ {fmt(calc.gbpUsd)}</div>
        <div className="py-2 text-red-700 font-bold">Total</div>
      </div>

      {/* Slips section (collapsed by default — expand to enter Fill & Credit slips) */}
      <details className="border-t-2 border-slate-900 bg-slate-50">
        <summary className="cursor-pointer px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-100">
          Fill &amp; Credit Slips ({slips.length}) — positive = Fill, negative = Credit
        </summary>
        <div className="p-3 space-y-2">
          {slips.map((s, idx) => (
            <div key={idx} className="grid grid-cols-[40px_1fr_1fr_1fr_40px] gap-2 items-center">
              <span className="text-xs text-slate-500">#{idx + 1}</span>
              <NumInput value={s.amount || ""} placeholder="Amount (+/-)"
                onChange={(v) => updateSlip(idx, "amount", v)}
                className={`h-7 text-right tabular-nums text-xs px-2 border rounded-md ${Number(s.amount) > 0 ? "text-red-700" : Number(s.amount) < 0 ? "text-emerald-700" : ""}`} />
              <Input value={s.slip_number || ""} placeholder="Slip Number"
                onChange={(e) => updateSlip(idx, "slip_number", e.target.value)}
                className="h-7 text-xs" />
              <Input type="time" value={s.time || ""}
                onChange={(e) => updateSlip(idx, "time", e.target.value)}
                className="h-7 text-xs" />
              <button onClick={() => removeSlip(idx)} className="text-slate-400 hover:text-red-600">×</button>
            </div>
          ))}
          <button onClick={addSlip} className="text-xs bg-amber-400 text-slate-900 px-2 py-1 rounded font-semibold">
            + Add Slip
          </button>
        </div>
      </details>
    </div>
  );
}

function CurrencyHeader({ children }) {
  return (
    <div className="bg-orange-100 text-center py-1.5 text-sm font-bold border-r border-slate-900 last:border-r-0">
      {children}
    </div>
  );
}

// Order of currency columns for ←→ navigation in AR Cash Count Sheet
const CASH_COLS = ["plaque", "usd", "eur", "try", "gbp"];

function DenomColumn({ denoms, fmtDenom, values, onChange, rows, currency, gameCode, tableNo }) {
  // Build padded denoms array so all columns have same row count
  const padded = [...denoms, ...Array(Math.max(0, rows - denoms.length)).fill(null)];
  const focusEl = (el) => { el.focus(); el.select && el.select(); };
  // Arrow / Tab navigation:
  //   ↑↓     = previous/next denom in same currency column of same table
  //   ←→     = previous/next currency column
  //   Enter  = ↓ shortcut
  //   Tab    = left→right across columns, then down to next row (Excel-style)
  //   Shift+Tab reverses Tab
  const handleKey = (e, denom) => {
    const { key, shiftKey } = e;
    if (!["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Enter", "Tab"].includes(key)) return;
    const idx = padded.indexOf(denom);
    const colIdx = CASH_COLS.indexOf(currency);

    if (key === "Tab") {
      e.preventDefault();
      const sheet = e.currentTarget.closest("[data-cash-sheet]");
      if (!sheet) return;
      const next = (r, c) => sheet.querySelector(`[data-tab-row="${r}"][data-tab-col="${c}"]`);
      const findForward = () => {
        for (let c = colIdx + 1; c < CASH_COLS.length; c++) {
          const el = next(idx, c); if (el) return el;
        }
        for (let r = idx + 1; r < padded.length; r++) {
          for (let c = 0; c < CASH_COLS.length; c++) {
            const el = next(r, c); if (el) return el;
          }
        }
        return sheet.querySelector("[data-machine-total-row] input");
      };
      const findBack = () => {
        for (let c = colIdx - 1; c >= 0; c--) {
          const el = next(idx, c); if (el) return el;
        }
        for (let r = idx - 1; r >= 0; r--) {
          for (let c = CASH_COLS.length - 1; c >= 0; c--) {
            const el = next(r, c); if (el) return el;
          }
        }
        return null;
      };
      const el = shiftKey ? findBack() : findForward();
      if (el) focusEl(el);
      return;
    }

    e.preventDefault();
    let targetSel = "";
    if (key === "ArrowUp" && idx > 0) {
      targetSel = `[data-testid="cash-${gameCode}-${tableNo}-${currency}-${denoms[idx - 1]}"]`;
    } else if ((key === "ArrowDown" || key === "Enter") && idx < denoms.length - 1) {
      targetSel = `[data-testid="cash-${gameCode}-${tableNo}-${currency}-${denoms[idx + 1]}"]`;
    } else if (key === "ArrowLeft" && colIdx > 0) {
      const nextCol = CASH_COLS[colIdx - 1];
      targetSel = `[data-testid^="cash-${gameCode}-${tableNo}-${nextCol}-"]`;
    } else if (key === "ArrowRight" && colIdx < CASH_COLS.length - 1) {
      const nextCol = CASH_COLS[colIdx + 1];
      targetSel = `[data-testid^="cash-${gameCode}-${tableNo}-${nextCol}-"]`;
    } else return;
    const exactSel = key === "ArrowLeft" || key === "ArrowRight"
      ? `[data-testid="cash-${gameCode}-${tableNo}-${CASH_COLS[colIdx + (key === "ArrowRight" ? 1 : -1)]}-${denom}"]`
      : targetSel;
    let el = document.querySelector(exactSel);
    if (!el) el = document.querySelector(targetSel);
    if (el) focusEl(el);
  };
  return (
    <div className="border-r border-slate-900 last:border-r-0">
      {padded.map((d, idx) => {
        if (d === null) return <div key={`pad-${idx}`} className="h-7 border-b border-slate-200"></div>;
        const qty = Number(values?.[d] || 0);
        return (
          <div key={`${currency}-${d}`} className="grid grid-cols-[1fr_1fr] border-b border-slate-200 h-7">
            <div className="px-2 text-xs text-slate-700 flex items-center border-r border-slate-200">
              {fmtDenom(d)}
            </div>
            <NumInput
              value={qty || ""}
              onChange={(v) => onChange(d, v)}
              onKeyDown={(e) => handleKey(e, d)}
              className="text-right tabular-nums text-xs px-1 outline-none focus:bg-amber-50 w-full h-full"
              placeholder="0"
              data-testid={`cash-${gameCode}-${tableNo}-${currency}-${d}`}
              data-tab-row={idx}
              data-tab-col={CASH_COLS.indexOf(currency)}
            />
          </div>
        );
      })}
    </div>
  );
}

function OLD_GameTab() { return null; }  // placeholder

function TableDetail({ table, calc, lookups, rates, tableKey, updateTable, updateDenom }) {
  const slips = table.slips || [];
  const addSlip = () =>
    updateTable(tableKey, (t) => ({ ...t, slips: [...(t.slips || []), { amount: 0, slip_number: "", time: "" }] }));
  const updateSlip = (idx, field, val) =>
    updateTable(tableKey, (t) => {
      const arr = [...(t.slips || [])];
      arr[idx] = { ...arr[idx], [field]: field === "amount" ? Number(val) || 0 : val };
      return { ...t, slips: arr };
    });
  const removeSlip = (idx) =>
    updateTable(tableKey, (t) => ({ ...t, slips: (t.slips || []).filter((_, i) => i !== idx) }));

  return (
    <div className="p-4 bg-slate-50 border-t border-slate-300 space-y-4">
      {/* Slip entries (Fill & Credit Sheet — Amount + Slip# + Time) */}
      <div className="border border-slate-300 bg-white rounded">
        <div className="flex justify-between items-center bg-slate-900 text-amber-400 px-3 py-2">
          <div className="font-semibold text-sm">Fill &amp; Credit Slips (positive = Fill, negative = Credit)</div>
          <button onClick={addSlip} className="text-xs bg-amber-400 text-slate-900 px-2 py-1 rounded font-semibold">
            + Add Slip
          </button>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead className="bg-slate-100 text-slate-700">
              <tr>
                <th className="px-2 py-1 text-left w-10">#</th>
                <th className="px-2 py-1 text-right">Amount ($)</th>
                <th className="px-2 py-1 text-left">Slip Number</th>
                <th className="px-2 py-1 text-left">Time</th>
                <th className="px-2 py-1 w-10"></th>
              </tr>
            </thead>
            <tbody>
              {slips.length === 0 && (
                <tr><td colSpan="5" className="text-center text-slate-400 py-3 italic">No slips yet — click "Add Slip"</td></tr>
              )}
              {slips.map((s, idx) => (
                <tr key={idx} className="border-t border-slate-200">
                  <td className="px-2 py-1 text-slate-500">{idx + 1}</td>
                  <td className="px-1 py-0.5">
                    <Input className={`h-7 text-right tabular-nums text-xs ${Number(s.amount) > 0 ? "text-red-700" : Number(s.amount) < 0 ? "text-emerald-700" : ""}`}
                      type="number" value={s.amount || ""}
                      onChange={(e) => updateSlip(idx, "amount", e.target.value)}
                      placeholder="+ fill / - credit" />
                  </td>
                  <td className="px-1 py-0.5">
                    <Input className="h-7 text-xs" value={s.slip_number || ""}
                      onChange={(e) => updateSlip(idx, "slip_number", e.target.value)} placeholder="Slip#" />
                  </td>
                  <td className="px-1 py-0.5">
                    <Input className="h-7 text-xs" type="time" value={s.time || ""}
                      onChange={(e) => updateSlip(idx, "time", e.target.value)} />
                  </td>
                  <td className="px-2 text-right">
                    <button onClick={() => removeSlip(idx)} className="text-slate-400 hover:text-red-600 text-lg">×</button>
                  </td>
                </tr>
              ))}
              <tr className="border-t-2 border-slate-900 bg-amber-50">
                <td colSpan={2} className="px-2 py-1 text-right font-semibold">
                  Total Fill <span className="text-red-700 ml-2 tabular-nums">${fmt(calc.fill)}</span>
                </td>
                <td colSpan={3} className="px-2 py-1 text-left font-semibold">
                  Total Credit <span className="text-emerald-700 ml-2 tabular-nums">${fmt(calc.credit)}</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      {/* Denomination tables */}
      <div className="grid grid-cols-1 lg:grid-cols-5 gap-3">
        <DenomBox title="Plaque (Chip)" subtitle={`Total $${fmt(calc.plaque)}`}
          denoms={lookups.plaque_denoms} fmtDenom={(d) => d >= 1000 ? `$${(d/1000).toLocaleString("tr-TR")}k` : `$${d}`}
          values={table.plaque} onChange={(d, v) => updateDenom(tableKey, "plaque", d, v)} />
        <DenomBox title="$" subtitle={`Total $${fmt(calc.usd)}`}
          denoms={lookups.cash_usd_denoms} fmtDenom={(d) => `$${d}`}
          values={table.cash_usd} onChange={(d, v) => updateDenom(tableKey, "cash_usd", d, v)} />
        <DenomBox title="€" subtitle={`€${fmt(calc.eurRaw)} = $${fmt(calc.eurUsd)}`}
          denoms={lookups.cash_eur_denoms} fmtDenom={(d) => `€${d}`}
          values={table.cash_eur} onChange={(d, v) => updateDenom(tableKey, "cash_eur", d, v)} />
        <DenomBox title="₺" subtitle={`₺${fmt(calc.tryRaw)} = $${fmt(calc.tryUsd)}`}
          denoms={lookups.cash_try_denoms} fmtDenom={(d) => `₺${d}`}
          values={table.cash_try} onChange={(d, v) => updateDenom(tableKey, "cash_try", d, v)} />
        <DenomBox title="£" subtitle={`£${fmt(calc.gbpRaw)} = $${fmt(calc.gbpUsd)}`}
          denoms={lookups.cash_gbp_denoms} fmtDenom={(d) => `£${d}`}
          values={table.cash_gbp} onChange={(d, v) => updateDenom(tableKey, "cash_gbp", d, v)} />
      </div>

      {/* Difference */}
      <div className="bg-yellow-100 border-2 border-yellow-300 px-3 py-2 rounded text-xs flex justify-between max-w-md">
        <span className="font-semibold">Difference (Close − Float)</span>
        <span className={`font-bold tabular-nums ${calc.difference > 0 ? "text-emerald-700" : calc.difference < 0 ? "text-red-700" : ""}`}>
          ${fmt(calc.difference)}
        </span>
      </div>
    </div>
  );
}

function DenomBox({ title, subtitle, denoms, fmtDenom, values, onChange }) {
  return (
    <div className="border border-slate-300 bg-white">
      <div className="bg-slate-900 text-amber-400 px-2 py-1.5 text-center font-semibold text-sm">{title}</div>
      <table className="w-full text-xs">
        <thead>
          <tr className="bg-slate-100">
            <th className="px-1 py-1 border-r border-slate-300 w-1/3">Qty</th>
            <th className="px-1 py-1 border-r border-slate-300 w-1/3">Denom</th>
            <th className="px-1 py-1 w-1/3">Close</th>
          </tr>
        </thead>
        <tbody>
          {denoms.map((d) => {
            const qty = Number(values?.[d] || 0);
            return (
              <tr key={d} className="border-t border-slate-200">
                <td className="border-r border-slate-200 p-0">
                  <Input className="h-6 text-center tabular-nums text-xs border-none p-0.5"
                    type="number" value={qty || ""}
                    onChange={(e) => onChange(d, e.target.value)} />
                </td>
                <td className="px-1 text-center font-mono bg-slate-50 border-r border-slate-200">{fmtDenom(d)}</td>
                <td className="px-1 text-right tabular-nums">{qty ? fmt(qty * d) : "0"}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <div className="bg-amber-50 px-2 py-1 text-right text-xs font-semibold border-t-2 border-slate-900">{subtitle}</div>
    </div>
  );
}

function ResultPanel({ gameStats, totals, rates, tables, tableCalcs, lookups, slotDrop, slotResult, cashGameResult, onSlotDrop, onSlotResult, onCashGameResult }) {
  // Sum cash drops by currency across all tables
  const dropByCurrency = useMemo(() => {
    let usd = 0, eurRaw = 0, tryRaw = 0, gbpRaw = 0;
    tables.forEach((t) => {
      const c = tableCalcs[`${t.game_code}-${t.table_no}`];
      if (c) {
        usd += c.usd; eurRaw += c.eurRaw; tryRaw += c.tryRaw; gbpRaw += c.gbpRaw;
      }
    });
    return { usd, eurRaw, tryRaw, gbpRaw };
  }, [tables, tableCalcs]);

  const sd = Number(slotDrop) || 0;
  const sr = Number(slotResult) || 0;
  const cgr = Number(cashGameResult) || 0;
  // Excel: Total Casino Result (F11) = LG Result + Slot Result + Cash Game Result
  const totalCasinoResult = (totals.result || 0) + sr + cgr;

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3">
        <ResultCard label="Live Game Drop" value={totals.d} color="text-sky-700" />
        <ResultCard label="Live Game Result" value={totals.result} strong signed />
        <SlotInput label="Slot Result" value={slotResult} onChange={onSlotResult} testid="cash-slot-result" />
        <SlotInput label="Slot Drop" value={slotDrop} onChange={onSlotDrop} testid="cash-slot-drop" />
        <SlotInput label="Cash Game Result" value={cashGameResult} onChange={onCashGameResult} testid="cash-game-result" />
        <ResultCard label="Hold %" value={fmtPct(totals.hold) + "%"} strong />
      </div>

      <div className="border-2 border-amber-400 bg-gradient-to-br from-slate-900 to-slate-800 text-amber-300 rounded px-6 py-5 flex items-center justify-between shadow">
        <div className="text-sm uppercase tracking-[0.25em] font-semibold">Total Casino Result</div>
        <div className={`text-4xl font-bold tabular-nums ${totalCasinoResult < 0 ? "text-rose-400" : ""}`} data-testid="cash-total-casino-result">
          ${fmt(totalCasinoResult)}
        </div>
      </div>

      <div className="border-2 border-slate-900 bg-white">
        <div className="bg-slate-900 text-amber-400 px-3 py-2 font-semibold">Result Analysis — Cash Drop by Currency</div>
        <table className="w-full text-sm">
          <thead className="bg-slate-100 text-xs uppercase">
            <tr>
              <th className="px-3 py-2 text-left border-r border-slate-300">Currency</th>
              <th className="px-3 py-2 text-right border-r border-slate-300">Raw Amount</th>
              <th className="px-3 py-2 text-right border-r border-slate-300">Rate</th>
              <th className="px-3 py-2 text-right">$ Equivalent</th>
            </tr>
          </thead>
          <tbody>
            <tr className="border-t border-slate-200">
              <td className="px-3 py-2 font-mono border-r border-slate-200">$ Cash Drop</td>
              <td className="px-3 py-2 text-right tabular-nums border-r border-slate-200">${fmt(dropByCurrency.usd)}</td>
              <td className="px-3 py-2 text-right border-r border-slate-200">—</td>
              <td className="px-3 py-2 text-right tabular-nums font-semibold">${fmt(dropByCurrency.usd)}</td>
            </tr>
            <tr className="border-t border-slate-200">
              <td className="px-3 py-2 font-mono border-r border-slate-200">€ Cash Drop</td>
              <td className="px-3 py-2 text-right tabular-nums border-r border-slate-200">€{fmt(dropByCurrency.eurRaw)}</td>
              <td className="px-3 py-2 text-right border-r border-slate-200">{rates.eur}</td>
              <td className="px-3 py-2 text-right tabular-nums font-semibold">${fmt(dropByCurrency.eurRaw * Number(rates.eur || 0))}</td>
            </tr>
            <tr className="border-t border-slate-200">
              <td className="px-3 py-2 font-mono border-r border-slate-200">₺ Cash Drop</td>
              <td className="px-3 py-2 text-right tabular-nums border-r border-slate-200">₺{fmt(dropByCurrency.tryRaw)}</td>
              <td className="px-3 py-2 text-right border-r border-slate-200">{rates.try}</td>
              <td className="px-3 py-2 text-right tabular-nums font-semibold">${fmt(Number(rates.try || 0) ? dropByCurrency.tryRaw / Number(rates.try) : 0)}</td>
            </tr>
            <tr className="border-t border-slate-200">
              <td className="px-3 py-2 font-mono border-r border-slate-200">£ Cash Drop</td>
              <td className="px-3 py-2 text-right tabular-nums border-r border-slate-200">£{fmt(dropByCurrency.gbpRaw)}</td>
              <td className="px-3 py-2 text-right border-r border-slate-200">{rates.gbp}</td>
              <td className="px-3 py-2 text-right tabular-nums font-semibold">${fmt(dropByCurrency.gbpRaw * Number(rates.gbp || 0))}</td>
            </tr>
            <tr className="border-t-2 border-slate-900 bg-slate-100 font-bold">
              <td className="px-3 py-2 border-r border-slate-300">TOTAL DROP</td>
              <td colSpan={2} className="border-r border-slate-300"></td>
              <td className="px-3 py-2 text-right tabular-nums">${fmt(totals.d)}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div className="border-2 border-slate-900 bg-white">
        <div className="bg-slate-900 text-amber-400 px-3 py-2 font-semibold">Total Result Per Game</div>
        <table className="w-full text-sm">
          <thead className="bg-slate-100 text-xs uppercase">
            <tr>
              <th className="px-3 py-2 text-left border-r border-slate-300">Game</th>
              <th className="px-3 py-2 text-right border-r border-slate-300">Drop</th>
              <th className="px-3 py-2 text-right border-r border-slate-300">Result</th>
              <th className="px-3 py-2 text-right">Hold</th>
            </tr>
          </thead>
          <tbody>
            {gameStats.map((g) => (
              <tr key={g.code} className="border-t border-slate-200">
                <td className="px-3 py-1.5 font-medium border-r border-slate-200">{g.name}</td>
                <td className="px-3 py-1.5 text-right tabular-nums border-r border-slate-200">${fmt(g.drop)}</td>
                <td className="px-3 py-1.5 text-right tabular-nums border-r border-slate-200 font-semibold">${fmt(g.result)}</td>
                <td className="px-3 py-1.5 text-right tabular-nums">{fmtPct(g.hold)}%</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function ResultCard({ label, value, color, strong, signed }) {
  const isNumber = typeof value === "number";
  const neg = isNumber && value < 0;
  return (
    <div className="bg-white border border-slate-300 rounded p-3">
      <div className="text-xs uppercase tracking-wider text-slate-500">{label}</div>
      <div className={`text-2xl tabular-nums mt-1 ${color || ""} ${strong ? "font-bold" : "font-semibold"} ${signed && neg ? "text-rose-600" : ""}`}>
        {isNumber ? "$" + fmt(value) : value}
      </div>
    </div>
  );
}

function SlotInput({ label, value, onChange, testid }) {
  const num = Number(value) || 0;
  return (
    <div className="bg-amber-50 border-2 border-amber-300 rounded p-3">
      <div className="text-xs uppercase tracking-wider text-amber-800 font-semibold">{label}</div>
      <div className="flex items-center gap-1 mt-1">
        <span className={`text-xl font-semibold ${num < 0 ? "text-rose-600" : "text-slate-700"}`}>$</span>
        <NumInput
          value={value ?? ""}
          onChange={onChange}
          placeholder="0"
          data-testid={testid}
          className={`text-2xl font-bold tabular-nums bg-transparent focus-visible:outline-none px-0 h-auto w-full outline-none ${num < 0 ? "text-rose-600" : ""}`}
        />
      </div>
      <div className="text-[10px] text-amber-700 mt-0.5">Elle girilir · negatif için "-" ekleyin</div>
    </div>
  );
}

function HoldPanel({ lookups, tables, tableCalcs }) {
  return (
    <div className="space-y-4">
      {lookups.games.map((g) => {
        const gTables = tables.filter((t) => t.game_code === g.code);
        return (
          <div key={g.code} className="border-2 border-slate-900 bg-white overflow-x-auto">
            <div className="bg-slate-900 text-amber-400 px-3 py-2 font-semibold">{g.name}</div>
            <table className="w-full text-xs">
              <thead>
                <tr className="bg-slate-100">
                  <th className="px-2 py-1.5 text-left border-r border-slate-300 w-16">Metric</th>
                  {gTables.map((t) => (
                    <th key={t.table_no} className="px-2 py-1.5 border-r border-slate-300 text-center font-mono">
                      {g.code} {t.table_no}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {["drop", "result", "hold"].map((field) => (
                  <tr key={field} className="border-t border-slate-200">
                    <td className="px-2 py-1.5 font-semibold border-r border-slate-300 capitalize">{field}</td>
                    {gTables.map((t) => {
                      const c = tableCalcs[`${t.game_code}-${t.table_no}`] || {};
                      return (
                        <td key={t.table_no} className="px-2 py-1.5 text-right tabular-nums border-r border-slate-200">
                          {field === "hold" ? fmtPct(c[field]) + "%" : "$" + fmt(c[field])}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        );
      })}
    </div>
  );
}

// Table's — status matrix (Excel "Table's" sheet replica)
// For each table: shows "Table Game Closed" / "No Game Close" / "-" based on close_time and close_total
function TablesStatusPanel({ lookups, tables, tableCalcs }) {
  const statusOf = (t, calc) => {
    const hasTime = !!(t.close_time && t.close_time !== "" && t.close_time !== "00:00");
    const hasClose = (calc.closeTotal || 0) > 0;
    if (hasTime && hasClose) return { label: "Table Game Closed", color: "bg-emerald-100 text-emerald-800" };
    if (hasTime && !hasClose) return { label: "No Game Closed", color: "bg-amber-100 text-amber-800" };
    return { label: "-", color: "text-slate-400" };
  };
  return (
    <div className="space-y-4">
      {lookups.games.map((g) => {
        const gTables = tables.filter((t) => t.game_code === g.code);
        if (!gTables.length) return null;
        return (
          <div key={g.code} className="border-2 border-slate-900 bg-white">
            <div className="bg-slate-900 text-amber-400 px-3 py-2 font-semibold">{g.name}</div>
            <table className="w-full text-xs">
              <thead className="bg-slate-100">
                <tr>
                  <th className="px-3 py-2 text-left border-r border-slate-300 w-1/3">Table</th>
                  <th className="px-3 py-2 text-left border-r border-slate-300 w-1/4">Time</th>
                  <th className="px-3 py-2 text-right border-r border-slate-300">Float</th>
                  <th className="px-3 py-2 text-right border-r border-slate-300">Close</th>
                  <th className="px-3 py-2 text-left">Status</th>
                </tr>
              </thead>
              <tbody>
                {gTables.map((t) => {
                  const calc = tableCalcs[`${t.game_code}-${t.table_no}`] || {};
                  const st = statusOf(t, calc);
                  return (
                    <tr key={t.table_no} className="border-t border-slate-200">
                      <td className="px-3 py-1.5 font-mono border-r border-slate-200">{g.name} - {t.table_no}</td>
                      <td className="px-3 py-1.5 border-r border-slate-200 text-slate-600">{t.close_time || "—"}</td>
                      <td className="px-3 py-1.5 text-right tabular-nums border-r border-slate-200">${fmt0(calc.floatTotal || 0)}</td>
                      <td className="px-3 py-1.5 text-right tabular-nums border-r border-slate-200">${fmt0(calc.closeTotal || 0)}</td>
                      <td className="px-3 py-1.5">
                        <span className={`px-2 py-0.5 rounded font-semibold ${st.color}`}>{st.label}</span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        );
      })}
    </div>
  );
}

function Hdr({ children, center, className = "" }) {
  return (
    <div className={`bg-slate-900 text-amber-400 uppercase tracking-normal font-bold text-[11px] leading-tight px-2 py-1.5 border-r border-slate-700 last:border-r-0 ${center ? "text-center" : ""} ${className}`}>
      {children}
    </div>
  );
}
function Cell({ children, num, strong, className = "" }) {
  return (
    <div className={`px-2 py-1 border-r border-t-2 border-t-slate-900 border-slate-300 last:border-r-0 text-xs ${num ? "text-right tabular-nums" : ""} ${strong ? "font-bold text-base" : ""} ${className}`}>
      {children}
    </div>
  );
}
function RateInput({ label, value, onChange }) {
  return (
    <div className="flex items-center gap-1">
      <span className="text-xs text-slate-500 italic">{label}</span>
      <Input className="h-7 text-xs p-1 border-slate-300 bg-amber-50" type="number" step="0.01"
        value={value === 0 || value === null || value === undefined ? "" : value}
        placeholder="0"
        onChange={(e) => onChange(e.target.value === "" ? 0 : Number(e.target.value))} />
    </div>
  );
}
