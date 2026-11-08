// Dealer Değerlendirme — exact port of "Dealer Performans 2024 MASTER.xlsx" (sheet "Points").
//
// Per row (25 rows per game):
//   Aktif süre  F = E − D                           (çıkış − giriş, Excel time = fraction of a day)
//   Point       G = IFERROR((B × C / 1000) / F, 0)  (B = box/oyuncu sayısı, C = spin/el)
// Summary (count 1..8):
//   avg point = IFERROR(AVERAGEIFS(G, B, n), 0)
//   avg time  = IFERROR(AVERAGEIFS(F, B, n), 0)
// Aktif süre colouring (conditional format): = 0 green, < 00:20 red, > 00:20 yellow.

import api from "@/lib/api";

export const DEALER_GAMES = [
  { key: "blackjack", name: "BlackJack", countLabel: "Box Sayısı" },
  { key: "card", name: "Card Game", countLabel: "Oyuncu Sayısı" },
  { key: "roulette", name: "Roulette", countLabel: "Oyuncu Sayısı" },
];

export const DEALER_ROWS = 25;
export const SUMMARY_COUNTS = [1, 2, 3, 4, 5, 6, 7, 8];
export const THRESHOLD_MIN = 20;

export const emptyRow = () => ({ count: "", spins: "", start: "", end: "" });
export const emptyGames = () =>
  Object.fromEntries(DEALER_GAMES.map((g) => [g.key, Array.from({ length: DEALER_ROWS }, emptyRow)]));

// Pad / trim saved rows to exactly DEALER_ROWS
export const normalizeGames = (games) =>
  Object.fromEntries(DEALER_GAMES.map((g) => {
    const saved = (games && games[g.key]) || [];
    return [g.key, Array.from({ length: DEALER_ROWS }, (_, i) => {
      const r = saved[i] || {};
      return { count: r.count ?? "", spins: r.spins ?? "", start: r.start || "", end: r.end || "" };
    })];
  }));

const num = (v) => (v === "" || v === null || v === undefined ? 0 : Number(v) || 0);

export const toMin = (hhmm) => {
  if (!hhmm || !/^\d{1,2}:\d{2}$/.test(hhmm)) return null;
  const [h, m] = hhmm.split(":").map(Number);
  return h * 60 + m;
};

// Aktif süre in minutes. A shift that passes midnight (çıkış < giriş) adds 24h —
// in Excel that case produced a negative time (####).
export const activeMinutes = (row) => {
  const s = toMin(row.start), e = toMin(row.end);
  if (s === null || e === null) return 0;
  let d = e - s;
  if (d < 0) d += 1440;
  return d;
};

export const hasTimes = (row) => toMin(row.start) !== null && toMin(row.end) !== null;

export const rowPoint = (row) => {
  const days = activeMinutes(row) / 1440;
  if (!days) return 0; // IFERROR(.../0, 0)
  return (num(row.count) * num(row.spins) / 1000) / days;
};

export const summaryFor = (rows, n) => {
  const hit = rows.filter((r) => r.count !== "" && r.count !== null && Number(r.count) === n);
  if (!hit.length) return { n, avgPoint: 0, avgMin: 0, rows: 0 };
  return {
    n,
    avgPoint: hit.reduce((s, r) => s + rowPoint(r), 0) / hit.length,
    avgMin: hit.reduce((s, r) => s + activeMinutes(r), 0) / hit.length,
    rows: hit.length,
  };
};

// Overall average point of the rows that are actually filled in (list page / quick view)
export const gameAverage = (rows) => {
  const filled = (rows || []).filter((r) => num(r.count) > 0 && hasTimes(r));
  if (!filled.length) return null;
  return filled.reduce((s, r) => s + rowPoint(r), 0) / filled.length;
};

// Excel "hh:mm" display (truncates seconds)
export const fmtMin = (mins) => {
  const total = Math.floor(Number(mins || 0) + 1e-9);
  return `${String(Math.floor(total / 60)).padStart(2, "0")}:${String(total % 60).padStart(2, "0")}`;
};

export const fmtPoint = (v) =>
  Number(v || 0).toLocaleString("tr-TR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export async function downloadDealerPdf(id, dealer, date) {
  const r = await api.get(`/dealer-evals/${id}/pdf`, { responseType: "blob" });
  const url = URL.createObjectURL(r.data);
  const a = document.createElement("a");
  a.href = url;
  a.download = `dealer_${(dealer || "dealer").replace(/[^\p{L}\p{N}_-]+/gu, "_")}_${date || ""}.pdf`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// Conditional format of the Aktif süre cell; rows without times stay neutral
export const durationTone = (row) => {
  if (!hasTimes(row)) return "";
  const m = activeMinutes(row);
  if (m === 0) return "bg-[#C6EFCE] text-[#006100]";
  if (m < THRESHOLD_MIN) return "bg-[#FFC7CE] text-[#9C0006]";
  if (m > THRESHOLD_MIN) return "bg-[#FFEB9C] text-[#9C5700]";
  return "";
};
