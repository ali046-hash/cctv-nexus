import { useState } from "react";
import { useAuth } from "@/contexts/AuthContext";
import { Navigate } from "react-router-dom";
import { AlertTriangle, Eye, EyeOff, Lock, LogIn, User } from "lucide-react";
import { TID } from "@/constants/testIds";

const LOGO = "/cctv-nexus-logo.png";

// Sign-in: the original NEXUS logo, whole and undistorted, on a full-screen stage; a compact
// form beside it. Dark by design whatever theme the account uses.
export default function Login() {
  const { user, login, error } = useAuth();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [show, setShow] = useState(false);
  const [loading, setLoading] = useState(false);

  if (user) return <Navigate to="/incidents" replace />;

  const onSubmit = async (e) => {
    e.preventDefault();
    setLoading(true);
    await login(username, password);
    setLoading(false);
  };

  return (
    <div className="nx-fixed-palette relative min-h-screen w-full overflow-hidden text-slate-100" data-testid="login-page"
         style={{ background: "radial-gradient(1200px 800px at 30% 45%, #0b1d36 0%, #050b16 55%, #010307 100%)" }}>
      {/* Fine grid and gold horizon: the stage */}
      <div className="absolute inset-0 opacity-[0.07]" aria-hidden
           style={{ backgroundImage: "linear-gradient(rgba(148,163,184,.6) 1px, transparent 1px), linear-gradient(90deg, rgba(148,163,184,.6) 1px, transparent 1px)", backgroundSize: "64px 64px" }} />
      <div className="absolute left-0 right-0 bottom-[11%] h-px opacity-60" aria-hidden
           style={{ background: "linear-gradient(90deg, transparent, rgba(212,172,79,.55) 30%, rgba(56,189,248,.45) 55%, transparent)" }} />

      <div className="relative z-10 min-h-screen flex items-center justify-center gap-[clamp(2rem,5vw,6rem)] px-[4vw] py-8 flex-wrap">
        {/* The logo stage: the whole image, never cropped (object-contain in a square) */}
        <div className="relative shrink-0" style={{ width: "min(76vh, 52vw)", aspectRatio: "1 / 1" }} data-testid="login-logo-stage">
          <div className="absolute -inset-6 rounded-[2.5rem] blur-3xl opacity-60" aria-hidden
               style={{ background: "radial-gradient(closest-side, rgba(56,189,248,.28), rgba(212,172,79,.08), transparent)" }} />
          <div className="relative w-full h-full rounded-[1.75rem] overflow-hidden ring-1 ring-white/10 shadow-[0_40px_120px_-40px_rgba(0,0,0,.9)]"
               style={{ background: "#03070f" }}>
            <img src={LOGO} alt="CCTV NEXUS · Operations Management System" className="w-full h-full object-contain" draggable={false} />
          </div>
        </div>

        {/* Sign-in panel */}
        <div className="w-[21rem] shrink-0" data-testid="login-panel">
          <div className="rounded-2xl border border-white/10 bg-[rgba(8,13,25,0.72)] backdrop-blur-xl px-7 pt-7 pb-6 shadow-[0_30px_80px_-30px_rgba(0,0,0,.9)]">
            <div className="text-[0.62rem] tracking-[0.3em] uppercase font-bold text-amber-400">CCTV NEXUS</div>
            <h1 className="mt-2 text-[1.45rem] font-bold text-white tracking-tight">Sign In</h1>
            <p className="text-[0.8rem] text-slate-400 mt-1">Hesabınızla devam edin.</p>
            <div className="mt-5 h-px bg-gradient-to-r from-amber-400/50 via-white/10 to-transparent" />

            <form onSubmit={onSubmit} className="mt-5 space-y-3.5">
              <div>
                <label htmlFor="username" className="block text-[0.68rem] font-semibold uppercase tracking-[0.14em] text-slate-400 mb-1.5">Username</label>
                <div className="relative">
                  <User className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-slate-500" aria-hidden />
                  <input data-testid={TID.loginEmail} id="username" type="text" required autoComplete="username" autoFocus
                         value={username} onChange={(e) => setUsername(e.target.value)} className="nx-login-field" spellCheck={false} />
                </div>
              </div>
              <div>
                <label htmlFor="password" className="block text-[0.68rem] font-semibold uppercase tracking-[0.14em] text-slate-400 mb-1.5">Password</label>
                <div className="relative">
                  <Lock className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-slate-500" aria-hidden />
                  <input data-testid={TID.loginPassword} id="password" type={show ? "text" : "password"} required autoComplete="current-password"
                         value={password} onChange={(e) => setPassword(e.target.value)} className="nx-login-field pr-10" />
                  <button type="button" onClick={() => setShow((s) => !s)} data-testid="login-toggle-password"
                          className="absolute right-2 top-1/2 -translate-y-1/2 p-1.5 rounded-md text-slate-400 hover:text-amber-300 focus-visible:outline-2 focus-visible:outline-amber-400"
                          aria-label={show ? "Şifreyi gizle" : "Şifreyi göster"} aria-pressed={show}>
                    {show ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                  </button>
                </div>
              </div>

              {error && (
                <div role="alert" data-testid="login-error"
                     className="flex items-start gap-2.5 rounded-lg border border-red-400/30 bg-red-500/10 px-3 py-2.5 text-[0.8rem] text-red-200">
                  <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0 text-red-300" />
                  <span>{error === "Invalid username or password" ? "Kullanıcı adı ya da şifre hatalı." : error}</span>
                </div>
              )}

              <button data-testid={TID.loginSubmit} type="submit" disabled={loading}
                      className="nx-btn-gold w-full h-10 mt-1 rounded-lg inline-flex items-center justify-center gap-2 text-[0.88rem] tracking-wide disabled:opacity-60">
                <LogIn className="w-4 h-4" /> {loading ? "Signing in…" : "Sign In"}
              </button>
            </form>
          </div>
          <div className="mt-4 text-center text-[0.7rem] text-slate-400 leading-relaxed">
            Yalnızca yetkili personel · Hesapları sistem yöneticiniz açar.
          </div>
        </div>
      </div>
    </div>
  );
}
