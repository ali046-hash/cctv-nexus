import { useEffect, useMemo, useRef, useState } from "react";
import api from "@/lib/api";
import { Calendar } from "lucide-react";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";

const TR_MONTHS = [
  "Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran",
  "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık",
];

function currentMonth() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

function formatLabel(month, isCurrent) {
  const [y, m] = month.split("-");
  const idx = Math.max(0, Math.min(11, Number(m) - 1));
  return `${TR_MONTHS[idx]} ${y}${isCurrent ? " (Bu Ay)" : ""}`;
}

/**
 * MonthTabs - horizontal pill bar that lets the user switch between months.
 *
 * Props:
 *  - endpoint: "/incidents/months" | "/cashcounts/months" | "/tipcounts/months"
 *  - value: selected month YYYY-MM
 *  - onChange: (month) => void
 */
export default function MonthTabs({ endpoint, value, onChange }) {
  const [months, setMonths] = useState([]);
  const cur = useMemo(currentMonth, []);
  // Latest props for the one-off "select current month" step after loading
  const pending = useRef({ value, onChange });
  pending.current = { value, onChange };

  useEffect(() => {
    let cancelled = false;
    const selectDefault = () => {
      if (!pending.current.value) pending.current.onChange(cur);
    };
    api.get(endpoint)
      .then((r) => {
        if (cancelled) return;
        const list = r.data || [];
        // The current month is always offered, even without records
        setMonths(list.some((x) => x.month === cur) ? list : [{ month: cur, count: 0 }, ...list]);
        selectDefault();
      })
      .catch(() => {
        if (cancelled) return;
        setMonths([{ month: cur, count: 0 }]);
        selectDefault();
      });
    return () => { cancelled = true; };
  }, [endpoint, cur]);

  if (months.length === 0) return null;

  const [vy, vm] = (value || cur).split("-");
  const counts = Object.fromEntries(months.map((m) => [m.month, m.count]));
  const years = [...new Set([cur.slice(0, 4), vy, ...months.map((m) => m.month.slice(0, 4))])].sort().reverse();

  return (
    <div className="flex items-center gap-2" data-testid="month-tabs">
      <Calendar className="w-4 h-4 text-slate-400 shrink-0" />
      <Select value={vy} onValueChange={(y) => onChange(`${y}-${vm}`)}>
        <SelectTrigger className="w-28 bg-white" data-testid="month-year-select"><SelectValue /></SelectTrigger>
        <SelectContent>{years.map((y) => <SelectItem key={y} value={y}>{y}</SelectItem>)}</SelectContent>
      </Select>
      <Select value={vm} onValueChange={(m) => onChange(`${vy}-${m}`)}>
        <SelectTrigger className="w-48 bg-white" data-testid="month-month-select"><SelectValue /></SelectTrigger>
        <SelectContent>
          {TR_MONTHS.map((name, i) => {
            const mm = String(i + 1).padStart(2, "0");
            const c = counts[`${vy}-${mm}`];
            return (
              <SelectItem key={mm} value={mm} data-testid={`month-tab-${vy}-${mm}`}>
                {name}{`${vy}-${mm}` === cur ? " (Bu Ay)" : ""}{c ? ` · ${c}` : ""}
              </SelectItem>
            );
          })}
        </SelectContent>
      </Select>
    </div>
  );
}

export { currentMonth, TR_MONTHS };
