import { FileText, CheckCircle2, XCircle, Coins, Wallet, TrendingUp, TrendingDown, Dices, Receipt, CalendarDays, Hash } from "lucide-react";

const TINTS = {
  blue: { card: "from-sky-50 to-white border-sky-200/70", badge: "bg-sky-100 text-sky-600 ring-sky-200", bar: "bg-sky-400", text: "text-slate-900" },
  emerald: { card: "from-emerald-50 to-white border-emerald-200/70", badge: "bg-emerald-100 text-emerald-600 ring-emerald-200", bar: "bg-emerald-400", text: "text-emerald-700" },
  red: { card: "from-rose-50 to-white border-rose-200/70", badge: "bg-rose-100 text-rose-600 ring-rose-200", bar: "bg-rose-400", text: "text-rose-600" },
  amber: { card: "from-amber-50 to-white border-amber-200/70", badge: "bg-amber-100 text-amber-600 ring-amber-200", bar: "bg-amber-400", text: "text-slate-900" },
  indigo: { card: "from-indigo-50 to-white border-indigo-200/70", badge: "bg-indigo-100 text-indigo-600 ring-indigo-200", bar: "bg-indigo-400", text: "text-slate-900" },
};

export const STAT_ICONS = { FileText, CheckCircle2, XCircle, Coins, Wallet, TrendingUp, TrendingDown, Dices, Receipt, CalendarDays, Hash };

export default function StatCard({ label, value, tint = "blue", icon: Icon = FileText, valueClass, testId }) {
  const t = TINTS[tint] || TINTS.blue;
  return (
    <div
      data-testid={testId}
      className={`stat-card group relative overflow-hidden rounded-2xl border bg-gradient-to-br ${t.card} px-4 py-4 shadow-[0_6px_20px_-12px_rgba(15,23,42,0.35)] hover:shadow-[0_12px_28px_-14px_rgba(15,23,42,0.45)] hover:-translate-y-0.5 transition-[transform,box-shadow] duration-200`}
    >
      <div className="flex items-center gap-3">
        <div className={`w-11 h-11 rounded-full flex items-center justify-center ring-4 shrink-0 ${t.badge}`}>
          <Icon className="w-5 h-5" />
        </div>
        <div className="min-w-0">
          <div className="text-[10px] uppercase tracking-[0.14em] text-slate-500 font-semibold truncate">{label}</div>
          <div className={`text-2xl font-bold mt-0.5 tabular-nums ${valueClass || t.text}`}>{value}</div>
        </div>
      </div>
      <div className="absolute right-3 top-3 flex items-end gap-0.5 opacity-30 group-hover:opacity-70 transition-opacity" aria-hidden>
        {[6, 11, 8, 14].map((h, i) => (
          <span key={i} className={`w-1 rounded-sm ${t.bar}`} style={{ height: h }} />
        ))}
      </div>
    </div>
  );
}
