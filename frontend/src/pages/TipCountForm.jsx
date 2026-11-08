import { useEffect, useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useAutosave } from "@/lib/autosave";
import api, { API } from "@/lib/api";
import { useLookups } from "@/lib/lookups";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Card, CardContent } from "@/components/ui/card";
import { Save, Copy, Mail, Send, FileSpreadsheet, ArrowLeft, Coins } from "lucide-react";
import { toast } from "sonner";
import { TID } from "@/constants/testIds";
import SendEmailDialog from "@/components/SendEmailDialog";

const todayStr = () => new Date().toISOString().slice(0, 10);
const fmt = (n) => Math.round(Number(n || 0) + 1e-9).toLocaleString("tr-TR");

// Half-up to the nearest whole dollar (12.49 -> 12, 12.50 -> 13)
const roundHU = (n) => Math.round(Number(n || 0) + 1e-9);

// Build items: per game tables = only USD; tip boxes = chip+usd+eur+try+gbp
function buildItems(games, boxes) {
  const out = [];
  games.forEach((g) => {
    for (let i = 1; i <= g.tables; i++) {
      out.push({
        name: `${g.name} - ${i}`,
        code: `${g.code}-${i}`,
        gameCode: g.code,
        kind: "table",
        usd: 0, chip: 0, eur: 0, try: 0, gbp: 0,
      });
    }
  });
  boxes.forEach((b) =>
    out.push({
      name: b, code: b, gameCode: "BOX", kind: "box",
      usd: 0, chip: 0, eur: 0, try: 0, gbp: 0,
    })
  );
  return out;
}

function computeTotal(it, rates) {
  const r = rates || {};
  const usd = Number(it.usd || 0);
  const chip = Number(it.chip || 0); // chip is already USD-equivalent
  const eur = Number(it.eur || 0) * Number(r.eur || 0);
  const tr = r.try ? Number(it.try || 0) / Number(r.try) : 0;
  const gbp = Number(it.gbp || 0) * Number(r.gbp || 0);
  return roundHU(usd + chip + eur + tr + gbp);
}

export default function TipCountForm() {
  const { id } = useParams();
  const navigate = useNavigate();
  const isNew = !id || id === "new";
  const lookups = useLookups();

  const [form, setForm] = useState({
    date: todayStr(),
    rates: { try: 0, eur: 0, gbp: 0 },
    items: [],
    notes: "",
  });
  const [report, setReport] = useState(null);
  const [loading, setLoading] = useState(false);
  const [emailOpen, setEmailOpen] = useState(false);

  useEffect(() => {
    if (!lookups) return;
    if (isNew) {
      setForm((f) => ({ ...f, items: buildItems(lookups.games, lookups.tip_boxes) }));
    } else {
      api.get(`/tipcounts/${id}`).then((r) => {
        setReport(r.data);
        // Rebuild items from CURRENT lookups (handles game/table count changes after table reduction)
        // Then merge in saved values where the (code, kind) matches.
        const fresh = buildItems(lookups.games, lookups.tip_boxes);
        const savedMap = new Map((r.data.items || []).map((it) => [it.code || it.name, it]));
        const items = fresh.map((it) => {
          const saved = savedMap.get(it.code);
          if (!saved) return it;
          return { ...it, usd: saved.usd || 0, chip: saved.chip || 0, eur: saved.eur || 0, try: saved.try || 0, gbp: saved.gbp || 0 };
        });
        setForm({
          date: r.data.date || todayStr(),
          rates: r.data.rates || { try: 0, eur: 0, gbp: 0 },
          items,
          notes: r.data.notes || "",
        });
      }).catch((err) => {
        if (err.response?.status === 404) {
          toast.error("Record not found — it may have been deleted.");
          navigate("/tip-count", { replace: true });
        } else {
          toast.error("Failed to load record");
        }
      });
    }
  }, [lookups, id, isNew, navigate]);

  // Per-game category totals
  const gameStats = useMemo(() => {
    if (!lookups) return [];
    const map = {};
    lookups.games.forEach((g) => (map[g.code] = { code: g.code, name: g.name, total: 0 }));
    form.items.forEach((it) => {
      if (it.kind === "table") {
        const code = it.gameCode || (it.code || "").split("-")[0];
        if (map[code]) map[code].total += computeTotal(it, form.rates);
      }
    });
    return Object.values(map);
  }, [form.items, form.rates, lookups]);

  const boxTotal = useMemo(
    () => form.items.filter((it) => it.kind === "box").reduce((s, it) => s + computeTotal(it, form.rates), 0),
    [form.items, form.rates]
  );
  const gamesTotal = useMemo(() => gameStats.reduce((s, g) => s + g.total, 0), [gameStats]);
  const grandTotal = gamesTotal + boxTotal;

  const updateRow = (idx, key, val) =>
    setForm((f) => {
      const arr = [...f.items];
      arr[idx] = { ...arr[idx], [key]: val };
      return { ...f, items: arr };
    });

  const save = async ({ auto = false } = {}) => {
    setLoading(true);
    try {
      const payload = {
        date: form.date,
        rates: form.rates,
        notes: form.notes,
        items: form.items.map((it) => ({
          ...it,
          usd: Number(it.usd || 0),
          chip: Number(it.chip || 0),
          eur: Number(it.eur || 0),
          try: Number(it.try || 0),
          gbp: Number(it.gbp || 0),
        })),
      };
      const resp = isNew
        ? await api.post("/tipcounts", payload)
        : await api.put(`/tipcounts/${id}`, payload);
      setReport(resp.data);
      toast.success(auto ? "Otomatik kaydedildi" : "Saved");
      if (isNew) navigate(`/tip-count/${resp.data.id}`, { replace: true });
    } catch { toast.error("Save failed"); }
    finally { setLoading(false); }
  };

  const reportText = useMemo(() => {
    const L = [
      "TIP COUNT",
      `Date: ${form.date}`,
      `Exchange For $:  TL ${form.rates.try}   € ${form.rates.eur}   £ ${form.rates.gbp}`,
      "",
      "Per Game ($)",
      "------------",
    ];
    gameStats.forEach((g) => L.push(`${g.name.padEnd(18)}  ${fmt(g.total).padStart(12)}`));
    L.push("");
    L.push("Tip Boxes");
    L.push("---------");
    form.items.filter((it) => it.kind === "box").forEach((it) => {
      L.push(`${it.name.padEnd(18)}  ${fmt(computeTotal(it, form.rates)).padStart(12)}`);
    });
    L.push("");
    L.push(`GRAND TOTAL: ${fmt(grandTotal)} $`);
    return L.join("\n");
  }, [form, gameStats, grandTotal]);

  const copy = async () => {
    try { await navigator.clipboard.writeText(reportText); toast.success("Copied"); }
    catch { toast.error("Copy failed"); }
  };
  const mailto = () => {
    window.location.href = `mailto:?subject=${encodeURIComponent(`Tip Count - ${form.date}`)}&body=${encodeURIComponent(reportText)}`;
  };
  const exportExcel = () => {
    if (!report?.id) { toast.error("Save first"); return; }
    const token = localStorage.getItem("auth_token");
    fetch(`${API}/tipcounts/${report.id}/excel`, {
      credentials: "include",
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    }).then((r) => r.blob()).then((blob) => {
      const link = document.createElement("a");
      link.href = window.URL.createObjectURL(blob);
      link.download = `tip_count_${form.date}.pdf`;
      link.click();
    });
  };

  const autosaveRef = useAutosave(save);
  if (!lookups) return <div className="text-slate-500">Loading…</div>;


  return (
    <div className="space-y-4" ref={autosaveRef}>
      <div className="flex items-center justify-between gap-4 flex-wrap">
        <div>
          <button onClick={() => navigate("/tip-count")} className="text-sm text-slate-500 hover:text-slate-900 inline-flex items-center gap-1">
            <ArrowLeft className="w-4 h-4" /> Back
          </button>
          <h1 className="text-2xl font-semibold mt-1 flex items-center gap-3"><Coins className="w-6 h-6" />Tip Count</h1>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button data-testid={TID.tipSave} onClick={save} disabled={loading} className="bg-slate-900 text-white hover:bg-slate-800">
            <Save className="w-4 h-4 mr-2" /> {isNew ? "Save" : "Update"}
          </Button>
          <Button data-testid={TID.tipCopy} onClick={copy} variant="outline">
            <Copy className="w-4 h-4 mr-2" /> Copy
          </Button>
          <Button data-testid={TID.tipMail} onClick={mailto} variant="outline">
            <Mail className="w-4 h-4 mr-2" /> Mailto
          </Button>
          <Button
            data-testid="tip-send-mail-btn"
            onClick={() => { if (!report?.id) { toast.error("Save first"); return; } setEmailOpen(true); }}
            className="bg-emerald-600 text-white hover:bg-emerald-700"
          >
            <Send className="w-4 h-4 mr-2" /> Send Mail
          </Button>
          <Button data-testid={TID.tipExcel} onClick={exportExcel} variant="outline">
            <FileSpreadsheet className="w-4 h-4 mr-2" /> PDF
          </Button>
        </div>
      </div>

      {/* === EXCEL-LIKE TOP STRIP === */}
      <div className="border-2 border-slate-900 bg-white">
        <div className="grid grid-cols-[120px_1fr_180px] text-xs">
          <Hdr>Date</Hdr>
          <Hdr center>Exchange For $</Hdr>
          <Hdr center>Grand Total</Hdr>

          <Cell>
            <Input
              data-testid={TID.tipDate}
              type="date"
              value={form.date}
              onChange={(e) => setForm((f) => ({ ...f, date: e.target.value }))}
              className="h-8 border-none p-1 text-xs font-mono"
            />
          </Cell>
          <Cell>
            <div className="grid grid-cols-3 gap-2">
              <RateInput label="TL" value={form.rates.try} onChange={(v) => setForm((f) => ({ ...f, rates: { ...f.rates, try: v } }))} />
              <RateInput label="€" value={form.rates.eur} onChange={(v) => setForm((f) => ({ ...f, rates: { ...f.rates, eur: v } }))} />
              <RateInput label="£" value={form.rates.gbp} onChange={(v) => setForm((f) => ({ ...f, rates: { ...f.rates, gbp: v } }))} />
            </div>
          </Cell>
          <Cell num strong>{fmt(grandTotal)} $</Cell>
        </div>
      </div>

      {/* === PER-GAME TOTAL ROW (Excel B4/E4/H4 etc.) === */}
      <div className="border-2 border-slate-900 bg-white overflow-x-auto">
        <table className="w-full text-xs">
          <thead>
            <tr className="bg-slate-900 text-amber-400">
              {gameStats.map((g) => (
                <th key={g.code} className="px-2 py-2 border-r border-slate-700 text-center font-semibold">
                  Total Tip {g.name}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            <tr>
              {gameStats.map((g) => (
                <td key={g.code} className="px-2 py-2 text-right tabular-nums border-r border-slate-200 font-bold">
                  {fmt(g.total)} $
                </td>
              ))}
            </tr>
          </tbody>
        </table>
      </div>

      {/* === PER-GAME TABLES (only $ tip per table) === */}
      <div className="grid grid-cols-1 lg:grid-cols-2 xl:grid-cols-3 gap-4" onKeyDown={arrowNav} data-testid="tip-tables-grid">
        {lookups.games.map((g) => {
          const rows = form.items
            .map((it, idx) => ({ it, idx }))
            .filter(({ it }) => it.kind === "table" && (it.gameCode || (it.code || "").split("-")[0]) === g.code);
          const sub = gameStats.find((s) => s.code === g.code);
          return (
            <div key={g.code} className="border-2 border-slate-900 bg-white">
              <div className="bg-slate-900 text-amber-400 px-3 py-2 text-sm font-semibold flex justify-between">
                <span>Total Tip {g.name}</span>
                <span className="text-xs tabular-nums">{fmt(sub?.total)} $</span>
              </div>
              <table className="w-full text-xs">
                <thead>
                  <tr className="bg-slate-100 text-slate-700">
                    <th className="px-2 py-1.5 text-left border-r border-slate-300">Table</th>
                    <th className="px-2 py-1.5 text-right">$ Tip</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map(({ it, idx }) => {
                    const amt = Number(it.usd || 0);
                    // Threshold rule: ≥ $2,000 → green row, > $0 but < $2,000 → red row, $0 → no tint
                    const rowColor = amt >= 2000
                      ? "bg-emerald-100 hover:bg-emerald-200"
                      : amt > 0
                        ? "bg-red-100 hover:bg-red-200"
                        : "hover:bg-amber-50/40";
                    return (
                      <tr key={idx} className={`border-t border-slate-200 ${rowColor}`}>
                        <td className="px-2 py-1 font-mono border-r border-slate-200">{it.name}</td>
                        <td className="px-1 py-0.5">
                          <Input className="h-7 text-right tabular-nums text-xs border-none p-1 bg-transparent"
                            type="number" placeholder="—" value={it.usd || ""}
                            onChange={(e) => updateRow(idx, "usd", e.target.value)} />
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

      {/* === TIP BOXES (Chip + $ + € + ₺ + £) === */}
      <div className="border-2 border-slate-900 bg-white overflow-x-auto" onKeyDown={arrowNav} data-testid="tip-boxes-grid">
        <div className="bg-slate-900 text-amber-400 px-3 py-2 text-sm font-semibold">Tip Boxes</div>
        <table className="w-full text-xs">
          <thead>
            <tr className="bg-slate-100 text-slate-700">
              <th className="px-2 py-1.5 text-left border-r border-slate-300">Box</th>
              <th className="px-2 py-1.5 text-right border-r border-slate-300 w-24">Chip</th>
              <th className="px-2 py-1.5 text-right border-r border-slate-300 w-24">$</th>
              <th className="px-2 py-1.5 text-right border-r border-slate-300 w-24">€</th>
              <th className="px-2 py-1.5 text-right border-r border-slate-300 w-24">₺</th>
              <th className="px-2 py-1.5 text-right border-r border-slate-300 w-24">£</th>
              <th className="px-2 py-1.5 text-right w-28">Total Tip</th>
            </tr>
          </thead>
          <tbody>
            {form.items
              .map((it, idx) => ({ it, idx }))
              .filter(({ it }) => it.kind === "box")
              .map(({ it, idx }) => {
                const t = computeTotal(it, form.rates);
                return (
                  <tr key={idx} className="border-t border-slate-200 hover:bg-amber-50/40">
                    <td className="px-2 py-1 font-mono border-r border-slate-200">{it.name}</td>
                    <td className="px-1 py-0.5 border-r border-slate-200">
                      <Input className="h-7 text-right tabular-nums text-xs border-none p-1" type="number" placeholder="—" value={it.chip || ""}
                        onChange={(e) => updateRow(idx, "chip", e.target.value)} />
                    </td>
                    <td className="px-1 py-0.5 border-r border-slate-200">
                      <Input className="h-7 text-right tabular-nums text-xs border-none p-1" type="number" placeholder="—" value={it.usd || ""}
                        onChange={(e) => updateRow(idx, "usd", e.target.value)} />
                    </td>
                    <td className="px-1 py-0.5 border-r border-slate-200">
                      <Input className="h-7 text-right tabular-nums text-xs border-none p-1" type="number" placeholder="—" value={it.eur || ""}
                        onChange={(e) => updateRow(idx, "eur", e.target.value)} />
                    </td>
                    <td className="px-1 py-0.5 border-r border-slate-200">
                      <Input className="h-7 text-right tabular-nums text-xs border-none p-1" type="number" placeholder="—" value={it.try || ""}
                        onChange={(e) => updateRow(idx, "try", e.target.value)} />
                    </td>
                    <td className="px-1 py-0.5 border-r border-slate-200">
                      <Input className="h-7 text-right tabular-nums text-xs border-none p-1" type="number" placeholder="—" value={it.gbp || ""}
                        onChange={(e) => updateRow(idx, "gbp", e.target.value)} />
                    </td>
                    <td className="px-2 py-1 text-right tabular-nums font-bold">{fmt(t)} $</td>
                  </tr>
                );
              })}
            <tr className="bg-slate-900 text-amber-400">
              <td colSpan={6} className="px-2 py-2 text-right font-semibold">Sum of Boxes</td>
              <td className="px-2 py-2 text-right tabular-nums font-bold">{fmt(boxTotal)} $</td>
            </tr>
          </tbody>
        </table>
      </div>

      <SendEmailDialog
        open={emailOpen}
        onOpenChange={setEmailOpen}
        defaultSubject={`Tip Count - ${form.date}`}
        defaultBody={reportText}
        kind="tipcount"
        recordId={report?.id}
      />
    </div>
  );
}

function Hdr({ children, center }) {
  return (
    <div className={`bg-slate-900 text-amber-400 uppercase tracking-wider font-semibold px-2 py-1.5 border-r border-slate-700 last:border-r-0 ${center ? "text-center" : ""}`}>
      {children}
    </div>
  );
}
function Cell({ children, num, strong }) {
  return (
    <div className={`px-2 py-1 border-r border-t-2 border-t-slate-900 border-slate-300 last:border-r-0 text-xs ${num ? "text-right tabular-nums" : ""} ${strong ? "font-bold text-base" : ""}`}>
      {children}
    </div>
  );
}
function RateInput({ label, value, onChange }) {
  return (
    <div className="flex items-center gap-1">
      <span className="text-xs text-slate-500">{label}</span>
      <Input className="h-7 text-xs p-1 border-slate-300" type="number" step="0.01"
        value={value === 0 || value === null || value === undefined ? "" : value}
        placeholder="0"
        onChange={(e) => onChange(e.target.value === "" ? 0 : Number(e.target.value))} />
    </div>
  );
}

const ARROWS = { ArrowUp: [0, -1], ArrowDown: [0, 1], ArrowLeft: [-1, 0], ArrowRight: [1, 0] };
function arrowNav(e) {
  const dir = ARROWS[e.key];
  if (!dir || e.target.tagName !== "INPUT") return;
  e.preventDefault();
  const r0 = e.target.getBoundingClientRect();
  const cx = r0.left + r0.width / 2, cy = r0.top + r0.height / 2;
  let best = null, bestScore = Infinity;
  e.currentTarget.querySelectorAll("input").forEach((el) => {
    if (el === e.target) return;
    const r = el.getBoundingClientRect();
    const dx = r.left + r.width / 2 - cx, dy = r.top + r.height / 2 - cy;
    const main = dx * dir[0] + dy * dir[1];
    if (main <= 1) return;
    const cross = Math.abs(dir[0] ? dy : dx);
    const score = main + cross * 4;
    if (score < bestScore) { bestScore = score; best = el; }
  });
  if (best) { best.focus(); best.select?.(); }
}
