import { useEffect, useState } from "react";
import { CalendarRange, Search, X } from "lucide-react";

// Search and date range of the list screens (top right of every module). The parent keeps the
// values; the search box reports its text after a short pause so lists do not reload per key.

export function useDebounced(value, ms = 300) {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

export function SearchBox({ value, onChange, placeholder = "Ara…", testId = "list-search", width = "17rem" }) {
  return (
    <label className="nx-field" style={{ width }} data-testid={`${testId}-box`}>
      <Search aria-hidden />
      <input
        data-testid={testId}
        type="search"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        aria-label={placeholder}
        className="nx-bare flex-1"
      />
      {value && (
        <button type="button" onClick={() => onChange("")} className="text-slate-400 hover:text-slate-700" aria-label="Aramayı temizle">
          <X />
        </button>
      )}
    </label>
  );
}

export function DateRange({ from, to, onChange, testId = "date-range" }) {
  const active = Boolean(from || to);
  return (
    <div className={`nx-field ${active ? "ring-1 ring-amber-500/50" : ""}`} data-testid={testId} title="Tarih aralığı">
      <CalendarRange aria-hidden />
      <input
        type="date"
        value={from || ""}
        max={to || undefined}
        onChange={(e) => onChange({ from: e.target.value, to })}
        aria-label="Başlangıç tarihi"
        data-testid={`${testId}-from`}
        className="nx-bare w-[8.6rem]"
      />
      <span className="text-slate-500 text-xs" aria-hidden>–</span>
      <input
        type="date"
        value={to || ""}
        min={from || undefined}
        onChange={(e) => onChange({ from, to: e.target.value })}
        aria-label="Bitiş tarihi"
        data-testid={`${testId}-to`}
        className="nx-bare w-[8.6rem]"
      />
      {active && (
        <button type="button" onClick={() => onChange({ from: "", to: "" })} className="text-slate-400 hover:text-slate-700" aria-label="Tarih aralığını temizle" data-testid={`${testId}-clear`}>
          <X />
        </button>
      )}
    </div>
  );
}

// The query string for the list endpoints and the reports
export function filterParams({ q, from, to, ...rest } = {}) {
  const p = new URLSearchParams();
  if (q && q.trim().length >= 2) p.set("q", q.trim());
  if (from) p.set("date_from", from);
  if (to) p.set("date_to", to);
  Object.entries(rest).forEach(([k, v]) => { if (v) p.set(k, v); });
  return p;
}

// Marks the searched text in a cell
export function highlight(text, q) {
  const value = text == null ? "" : String(text);
  if (!q || q.trim().length < 2 || !value) return value;
  const esc = q.trim().replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return value.split(new RegExp(`(${esc})`, "ig")).map((part, i) =>
    part.toLowerCase() === q.trim().toLowerCase()
      ? <mark key={i} className="bg-amber-200 text-slate-900 rounded px-0.5">{part}</mark>
      : <span key={i}>{part}</span>);
}

export function describeFilters({ q, from, to, month } = {}) {
  const parts = [];
  if (from || to) parts.push(`${from || "…"} – ${to || "…"}`);
  else if (month) parts.push(month);
  if (q && q.trim().length >= 2) parts.push(`“${q.trim()}”`);
  return parts.join(" · ");
}
