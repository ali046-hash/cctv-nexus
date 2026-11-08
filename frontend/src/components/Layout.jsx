import { useAuth } from "@/contexts/AuthContext";
import { Link, NavLink, Navigate, useLocation } from "react-router-dom";
import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { LogOut, ShieldAlert, Wallet, Coins, Users, Eye, UserX, BarChart3, History, KeyRound, Moon, Sun, BookOpen, TrendingUp, UserCheck, CalendarClock } from "lucide-react";
import PasswordDialog from "@/components/PasswordDialog";
import PageBanner from "@/components/PageBanner";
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

export default function Layout({ children }) {
  const { user, logout } = useAuth();
  const loc = useLocation();
  const mainRef = useRef(null);
  const [pwOpen, setPwOpen] = useState(false);
  const [night, setNight] = useState(() => localStorage.getItem("night_mode") === "1");
  useEffect(() => {
    document.documentElement.classList.toggle("night", night);
    localStorage.setItem("night_mode", night ? "1" : "0");
  }, [night]);

  // Global: prevent arrow keys from changing numeric values (only cell navigation).
  useEffect(() => {
    const isNumberInput = (t) => t && t.tagName === "INPUT" && t.type === "number";
    const stopStep = (e) => {
      if (!isNumberInput(e.target)) return;
      if (e.key === "ArrowUp" || e.key === "ArrowDown") {
        e.preventDefault();
      }
    };
    // Also block mouse-wheel step on focused number inputs.
    const stopWheel = (e) => {
      if (isNumberInput(document.activeElement) && document.activeElement === e.target) {
        e.preventDefault();
      }
    };
    document.addEventListener("keydown", stopStep, true);
    document.addEventListener("wheel", stopWheel, { passive: false, capture: true });
    return () => {
      document.removeEventListener("keydown", stopStep, true);
      document.removeEventListener("wheel", stopWheel, true);
    };
  }, []);

  const mods = user?.modules || [];
  const allowedItems = navItems.filter((i) => user?.role === "admin" || mods.includes(i.mod));
  const blocked = navItems.find((i) => loc.pathname.startsWith(i.to) && !allowedItems.includes(i));
  if (user && blocked) {
    return allowedItems.length ? <Navigate to={allowedItems[0].to} replace /> : (
      <div className="p-10 text-slate-600" data-testid="no-modules">Hesabınıza açık modül yok. Yöneticinize başvurun.</div>
    );
  }

  return (
    <div className="app-shell h-screen text-slate-900 flex overflow-hidden">
      <aside className="sidebar w-[218px] shrink-0 text-slate-100 flex flex-col relative overflow-hidden">
        <div className="px-4 py-5 border-b border-white/5">
          <Link to="/" className="flex items-center gap-3">
            <img
              src="/cctv-nexus-logo.png"
              alt="CCTV Nexus"
              className="w-12 h-12 object-contain drop-shadow-[0_0_14px_rgba(56,189,248,0.55)]"
            />
            <div className="leading-tight">
              <div className="text-[9px] uppercase tracking-[0.14em] whitespace-nowrap text-amber-400 font-semibold">Operations System</div>
              <div className="text-lg font-bold text-white">CCTV Nexus</div>
            </div>
          </Link>
        </div>
        <nav className="flex-1 py-4 space-y-1 px-3">
          {allowedItems.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              data-testid={item.tid}
              className={({ isActive }) =>
                `nav-item flex items-center gap-3 px-3 py-2.5 rounded-xl text-sm transition-[background-color,color,transform] duration-200 ${
                  isActive
                    ? "bg-gradient-to-r from-amber-300 to-amber-400 text-slate-950 font-semibold shadow-lg shadow-amber-500/25"
                    : "text-slate-300 hover:bg-white/5 hover:text-white hover:translate-x-0.5"
                }`
              }
            >
              <item.icon className="w-4 h-4" />
              {item.label}
            </NavLink>
          ))}
          {user?.role === "admin" && (
            <NavLink
              to="/stats"
              data-testid="nav-stats"
              className={({ isActive }) =>
                `nav-item flex items-center gap-3 px-3 py-2.5 rounded-xl text-sm transition-[background-color,color,transform] duration-200 ${
                  isActive
                    ? "bg-gradient-to-r from-amber-300 to-amber-400 text-slate-950 font-semibold shadow-lg shadow-amber-500/25"
                    : "text-slate-300 hover:bg-white/5 hover:text-white hover:translate-x-0.5"
                }`
              }
            >
              <BarChart3 className="w-4 h-4" />
              İstatistikler
            </NavLink>
          )}
          {user?.role === "admin" && (
            <NavLink
              to="/audit"
              data-testid="nav-audit"
              className={({ isActive }) =>
                `nav-item flex items-center gap-3 px-3 py-2.5 rounded-xl text-sm transition-[background-color,color,transform] duration-200 ${
                  isActive
                    ? "bg-gradient-to-r from-amber-300 to-amber-400 text-slate-950 font-semibold shadow-lg shadow-amber-500/25"
                    : "text-slate-300 hover:bg-white/5 hover:text-white hover:translate-x-0.5"
                }`
              }
            >
              <History className="w-4 h-4" />
              Değişiklik Geçmişi
            </NavLink>
          )}
          {user?.role === "admin" && (
            <NavLink
              to="/users"
              data-testid={TID.navUsers}
              className={({ isActive }) =>
                `nav-item flex items-center gap-3 px-3 py-2.5 rounded-xl text-sm transition-[background-color,color,transform] duration-200 ${
                  isActive
                    ? "bg-gradient-to-r from-amber-300 to-amber-400 text-slate-950 font-semibold shadow-lg shadow-amber-500/25"
                    : "text-slate-300 hover:bg-white/5 hover:text-white hover:translate-x-0.5"
                }`
              }
            >
              <Users className="w-4 h-4" />
              Users
            </NavLink>
          )}
        </nav>
        <div className="border-t border-white/5 px-4 py-4 text-xs">
          <div className="text-slate-400">Signed in as</div>
          <div className="font-medium truncate">{user?.username}</div>
          <div className="text-slate-500 mb-2">{user?.role}</div>
          <Button
            data-testid="night-mode-toggle"
            onClick={() => setNight((n) => !n)}
            variant="outline"
            size="sm"
            className="w-full mb-2 bg-transparent border-slate-700 text-slate-200 hover:bg-slate-800 hover:text-white"
          >
            {night ? <Sun className="w-3 h-3 mr-2 text-amber-300" /> : <Moon className="w-3 h-3 mr-2 text-sky-300" />}
            {night ? "Gündüz Modu" : "Gece Modu"}
          </Button>
          <Button
            data-testid="change-password-btn"
            onClick={() => setPwOpen(true)}
            variant="outline"
            size="sm"
            className="w-full mb-2 bg-transparent border-slate-700 text-slate-200 hover:bg-slate-800 hover:text-white"
          >
            <KeyRound className="w-3 h-3 mr-2" /> Şifremi Değiştir
          </Button>
          <PasswordDialog open={pwOpen} onOpenChange={setPwOpen} />
          <a
            href="/manual/CCTV_Nexus_Kullanim_Kilavuzu.pdf"
            target="_blank"
            rel="noopener noreferrer"
            data-testid="manual-pdf"
            className="flex items-center justify-center gap-2 w-full mb-2 px-3 py-1.5 rounded-md border border-slate-700 text-slate-200 text-xs hover:bg-slate-800 hover:text-white"
          >
            <BookOpen className="w-3 h-3" /> Kullanım Kılavuzu
          </a>
          <Button
            data-testid={TID.logout}
            onClick={logout}
            variant="outline"
            size="sm"
            className="w-full bg-transparent border-slate-700 text-slate-200 hover:bg-slate-800 hover:text-white"
          >
            <LogOut className="w-3 h-3 mr-2" /> Sign Out
          </Button>
          <div className="mt-3 pt-3 border-t border-white/5 flex items-center justify-center gap-2 text-[10px] font-semibold uppercase tracking-[0.18em] text-emerald-300" data-testid="system-active">
            <span className="w-2 h-2 rounded-full bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.9)] animate-pulse" />
            Sistem Aktif
          </div>
        </div>
      </aside>

      <main ref={mainRef} className="flex-1 overflow-y-auto relative">
        <PageBanner pathname={loc.pathname} />
        <div className={`${loc.pathname.startsWith("/cash-count/") ? "px-4" : "px-8"} py-6 relative`}>
          <div key={loc.pathname} className="page-enter">{children}</div>
        </div>
      </main>
      <ScrollToTopButton />
    </div>
  );
}
