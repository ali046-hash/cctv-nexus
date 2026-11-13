import { useAuth } from "@/contexts/AuthContext";
import { Link, NavLink, Navigate, useLocation } from "react-router-dom";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import api from "@/lib/api";
import {
  LogOut, ShieldAlert, Wallet, Coins, Users, Eye, UserX, BarChart3, History, KeyRound, TrendingUp, UserCheck,
  CalendarClock, Settings2,
} from "lucide-react";
import PasswordDialog from "@/components/PasswordDialog";
import PageBanner from "@/components/PageBanner";
import ThemePicker from "@/components/ThemePicker";
import { TID } from "@/constants/testIds";
import ScrollToTopButton from "@/components/ScrollToTopButton";

const navItems = [
  { to: "/incidents", mod: "incidents", label: "Incident Report", icon: ShieldAlert, tid: TID.navIncidents },
  { to: "/cash-count", mod: "cashcount", label: "Cash Count", icon: Wallet, tid: TID.navCash },
  { to: "/tip-count", mod: "tipcount", label: "Tip Count", icon: Coins, tid: TID.navTip },
  { to: "/cctv-log", mod: "cctvlog", label: "CCTV Log", icon: Eye, tid: "nav-cctv-log" },
  { to: "/blacklist", mod: "blacklist", label: "Blacklist", icon: UserX, tid: "nav-blacklist" },
  { to: "/visitors", mod: "cashcount", label: "Player Visit", icon: TrendingUp, tid: "nav-visitors" },
  { to: "/dealer-eval", mod: "dealer", label: "Dealer Değerlendirme", icon: UserCheck, tid: "nav-dealer-eval" },
  { to: "/manager-takip", mod: "manager", label: "Manager Takip", icon: CalendarClock, tid: "nav-manager-takip" },
];
const adminItems = [
  { to: "/stats", label: "İstatistikler", icon: BarChart3, tid: "nav-stats" },
  { to: "/audit", label: "Değişiklik Geçmişi", icon: History, tid: "nav-audit" },
  { to: "/users", label: "Kullanıcılar", icon: Users, tid: TID.navUsers },
  { to: "/system", label: "Sistem", icon: Settings2, tid: "nav-system" },
];

function NavItem({ item }) {
  return (
    <NavLink to={item.to} data-testid={item.tid} className={({ isActive }) => `nx-nav-item ${isActive ? "active" : ""}`}>
      <item.icon aria-hidden />
      <span className="truncate">{item.label}</span>
    </NavLink>
  );
}

export default function Layout({ children }) {
  const { user, logout } = useAuth();
  const loc = useLocation();
  const mainRef = useRef(null);
  const [pwOpen, setPwOpen] = useState(false);

  // Global: prevent arrow keys from changing numeric values (only cell navigation).
  useEffect(() => {
    const isNumberInput = (t) => t && t.tagName === "INPUT" && t.type === "number";
    const stopStep = (e) => {
      if (!isNumberInput(e.target)) return;
      if (e.key === "ArrowUp" || e.key === "ArrowDown") e.preventDefault();
    };
    // Also block mouse-wheel step on focused number inputs.
    const stopWheel = (e) => {
      if (isNumberInput(document.activeElement) && document.activeElement === e.target) e.preventDefault();
    };
    document.addEventListener("keydown", stopStep, true);
    document.addEventListener("wheel", stopWheel, { passive: false, capture: true });
    return () => {
      document.removeEventListener("keydown", stopStep, true);
      document.removeEventListener("wheel", stopWheel, true);
    };
  }, []);

  // A failed or overdue server backup is announced to admins once per browser session
  useEffect(() => {
    if (user?.role !== "admin" || sessionStorage.getItem("backup_alert_seen")) return;
    api.get("/backups/server-status").then(({ data }) => {
      const problems = data?.configured ? data.problems || [] : [];
      if (!problems.length) return;
      sessionStorage.setItem("backup_alert_seen", "1");
      toast.error(`Sunucu yedeği: ${problems[0]}`, {
        duration: 15000,
        description: `${problems.length > 1 ? `${problems.length - 1} sorun daha. ` : ""}Ayrıntı: Sistem → Yedekleme`,
      });
    }).catch(() => {});
  }, [user?.role]);

  const mods = user?.modules || [];
  const isAdmin = user?.role === "admin";
  const allowedItems = navItems.filter((i) => isAdmin || mods.includes(i.mod));
  const blocked = navItems.find((i) => loc.pathname.startsWith(i.to) && !allowedItems.includes(i));
  if (user && blocked) {
    return allowedItems.length ? <Navigate to={allowedItems[0].to} replace /> : (
      <div className="p-10 text-slate-600" data-testid="no-modules">Hesabınıza açık modül yok. Yöneticinize başvurun.</div>
    );
  }
  const initials = (user?.name || user?.username || "?").split(/\s+/).map((p) => p[0]).join("").slice(0, 2).toUpperCase();

  return (
    <div className="app-shell h-screen flex overflow-hidden">
      <aside className="nx-sidebar nx-fixed-palette w-[15.5rem] shrink-0 text-slate-100 flex flex-col relative overflow-hidden">
        <div className="px-5 pt-6 pb-5">
          <Link to="/" className="flex items-center gap-3" data-testid="brand">
            <img src="/cctv-nexus-logo.png" alt="CCTV Nexus" className="w-12 h-12 object-contain rounded-xl drop-shadow-[0_0_16px_rgba(56,189,248,0.35)]" />
            <div className="leading-tight min-w-0">
              <div className="text-[1.05rem] font-extrabold text-white tracking-tight">CCTV NEXUS</div>
              <div className="text-[0.6rem] uppercase tracking-[0.2em] text-amber-400 font-semibold mt-0.5 whitespace-nowrap">Operations System</div>
            </div>
          </Link>
        </div>
        <div className="mx-5 h-px bg-gradient-to-r from-transparent via-white/15 to-transparent" />
        <nav className="flex-1 overflow-y-auto px-3 pb-4" aria-label="Modüller">
          <div className="nx-nav-group">Operasyon</div>
          <div className="space-y-1">{allowedItems.map((item) => <NavItem key={item.to} item={item} />)}</div>
          {isAdmin && (
            <>
              <div className="nx-nav-group mt-2">Yönetim</div>
              <div className="space-y-1">{adminItems.map((item) => <NavItem key={item.to} item={item} />)}</div>
            </>
          )}
        </nav>
        <div className="border-t border-white/10 px-4 pt-4 pb-4 space-y-2.5 text-xs">
          <div className="flex items-center gap-3" data-testid="signed-in-user">
            <span className="w-9 h-9 rounded-full grid place-items-center text-[0.78rem] font-bold text-amber-200 bg-gradient-to-br from-amber-500/30 to-amber-700/10 ring-1 ring-amber-400/40">
              {initials}
            </span>
            <div className="min-w-0">
              <div className="font-semibold text-white truncate text-[0.82rem]">{user?.name || user?.username}</div>
              <div className="text-slate-400 truncate">{user?.username} · {isAdmin ? "yönetici" : "kullanıcı"}</div>
            </div>
          </div>
          <ThemePicker />
          <div className="grid grid-cols-2 gap-2">
            <button type="button" data-testid="change-password-btn" onClick={() => setPwOpen(true)}
                    className="h-8 inline-flex items-center justify-center gap-1.5 rounded-md bg-white/5 border border-white/10 text-slate-200 hover:bg-white/10">
              <KeyRound className="w-3.5 h-3.5" /> Şifre
            </button>
            <button type="button" data-testid={TID.logout} onClick={logout}
                    className="h-8 inline-flex items-center justify-center gap-1.5 rounded-md bg-white/5 border border-white/10 text-slate-200 hover:bg-red-500/20 hover:text-white hover:border-red-400/40">
              <LogOut className="w-3.5 h-3.5" /> Çıkış
            </button>
          </div>
          <PasswordDialog open={pwOpen} onOpenChange={setPwOpen} />
          <div className="pt-1 flex items-center justify-center gap-2 text-[0.6rem] font-semibold uppercase tracking-[0.2em] text-emerald-300" data-testid="system-active">
            <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.9)] animate-pulse" />
            Sistem Aktif
          </div>
        </div>
      </aside>

      <main ref={mainRef} className="flex-1 overflow-y-auto relative">
        <PageBanner pathname={loc.pathname} />
        <div className={`${loc.pathname.startsWith("/cash-count/") ? "px-5" : "px-9"} py-7 relative`}>
          <div key={loc.pathname} className="page-enter">{children}</div>
        </div>
      </main>
      <ScrollToTopButton />
    </div>
  );
}
