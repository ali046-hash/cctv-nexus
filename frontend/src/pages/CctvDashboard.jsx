import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Card, CardContent } from "@/components/ui/card";
import { Eye, Building2, UserRound, NotebookPen, Lock } from "lucide-react";
import api from "@/lib/api";

// The earlier look of this page (centred title, cards with coloured headers), with "Notlarım"
// (personal notes, visible only to their writer) as a fourth card in the same style
const CATEGORIES = [
  {
    path: "/cctv-log/casino",
    title: "CASINO LOG",
    subtitle: "Casino Günlüğü",
    desc: "Kumarhane içindeki gözetim, olay ve vardiya kayıtları",
    bg: "from-emerald-500 to-emerald-700",
    icon: Eye,
    tid: "cat-casino",
  },
  {
    path: "/cctv-log/hotel",
    title: "OTEL GÜNLÜĞÜ",
    subtitle: "Otel Günlüğü",
    desc: "Otel ortak alanları, lobi, giriş-çıkış kayıtları",
    bg: "from-slate-600 to-slate-800",
    icon: Building2,
    tid: "cat-hotel",
  },
  {
    path: "/cctv-log/player",
    title: "OYUNCU BİLGİLERİ",
    subtitle: "Oyuncu Bilgisi",
    desc: "Oyuncu profili, davranış ve VIP notları",
    bg: "from-rose-500 to-rose-700",
    icon: UserRound,
    tid: "cat-player",
  },
  {
    path: "/cctv-log/notlarim",
    title: "KENDİME NOT",
    subtitle: "Notlarım",
    desc: "Yalnızca sizin görebildiğiniz kişisel notlar",
    bg: "from-amber-400 to-amber-600",
    icon: NotebookPen,
    tid: "cat-notes",
    notes: true,
  },
];

export default function CctvDashboard() {
  const nav = useNavigate();
  const [notes, setNotes] = useState({ total: 0, pinned: 0 });
  useEffect(() => {
    api.get("/notes?limit=1").then((r) => setNotes((n) => ({ ...n, total: Number(r.headers["x-total-count"] || 0) }))).catch(() => {});
    api.get("/notes?pinned=true&limit=1").then((r) => setNotes((n) => ({ ...n, pinned: Number(r.headers["x-total-count"] || 0) }))).catch(() => {});
  }, []);

  return (
    <div className="space-y-8">
      <div className="text-center">
        <div className="text-xs uppercase tracking-[0.3em] text-amber-600">Surveillance</div>
        <h1 className="text-3xl sm:text-4xl font-semibold mt-2">CCTV Log Sistemine Hoş Geldiniz</h1>
        <div className="h-px bg-slate-200 w-24 mx-auto mt-4" />
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-6 max-w-[1450px] mx-auto">
        {CATEGORIES.map((c) => {
          const Icon = c.icon;
          return (
            <Card
              key={c.path}
              data-testid={c.tid}
              role="button"
              tabIndex={0}
              onClick={() => nav(c.path)}
              onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); nav(c.path); } }}
              className="cursor-pointer group border-slate-200 hover:border-amber-400 hover:-translate-y-1 transition-all duration-200 overflow-hidden"
            >
              <div className={`h-32 bg-gradient-to-br ${c.bg} flex items-center justify-center`}>
                <Icon className="w-16 h-16 text-white/90 drop-shadow-lg group-hover:scale-110 transition-transform" strokeWidth={1.5} />
              </div>
              <CardContent className="p-5 text-center">
                <div className="text-[11px] uppercase tracking-wider text-slate-500 font-semibold">
                  {c.title}
                </div>
                <h3 className="text-xl font-semibold text-slate-900 mt-1">{c.subtitle}</h3>
                <p className="text-xs text-slate-500 mt-2 leading-relaxed">{c.desc}</p>
                {c.notes && (
                  <p className="text-xs text-slate-500 mt-2 inline-flex items-center gap-1.5" data-testid="notes-count">
                    <Lock className="w-3 h-3" /> Özel · {notes.total} not · {notes.pinned} sabit
                  </p>
                )}
              </CardContent>
            </Card>
          );
        })}
      </div>
    </div>
  );
}
