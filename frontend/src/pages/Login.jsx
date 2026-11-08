import { useState } from "react";
import { useAuth } from "@/contexts/AuthContext";
import { Navigate } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { TID } from "@/constants/testIds";

const BG_URL = "/cctv-nexus-logo.png";

export default function Login() {
  const { user, login, error } = useAuth();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);

  if (user) return <Navigate to="/incidents" replace />;

  const onSubmit = async (e) => {
    e.preventDefault();
    setLoading(true);
    await login(username, password);
    setLoading(false);
  };

  return (
    <div
      className="min-h-screen flex items-center justify-center px-4 relative bg-black"
      style={{
        backgroundImage: `url(${BG_URL})`,
        backgroundSize: "contain",
        backgroundPosition: "center",
        backgroundRepeat: "no-repeat",
      }}
    >
      <div className="relative w-full max-w-md -translate-y-[15vh]">
        <div className="rounded-xl backdrop-blur-[2px] bg-black/25 border border-amber-400/50 shadow-[0_0_60px_rgba(250,204,21,0.15)] px-8 py-6">
          <h1 className="text-2xl font-semibold mb-1 text-white [text-shadow:0_2px_8px_rgba(0,0,0,0.95)]">Sign In</h1>
          <p className="text-sm text-white mb-6 [text-shadow:0_1px_6px_rgba(0,0,0,0.95)]">Continue with your account.</p>
          <form onSubmit={onSubmit} className="space-y-4">
            <div>
              <Label htmlFor="username" className="text-white [text-shadow:0_1px_6px_rgba(0,0,0,0.95)]">Username</Label>
              <Input
                data-testid={TID.loginEmail}
                id="username"
                type="text"
                required
                autoComplete="username"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder="admin"
                className="bg-white/95 border-white/30 text-slate-900"
              />
            </div>
            <div>
              <Label htmlFor="password" className="text-white [text-shadow:0_1px_6px_rgba(0,0,0,0.95)]">Password</Label>
              <Input
                data-testid={TID.loginPassword}
                id="password"
                type="password"
                required
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="bg-white/95 border-white/30 text-slate-900"
              />
            </div>
            {error && (
              <div className="text-sm text-red-200 bg-red-900/40 border border-red-500/40 rounded px-3 py-2">
                {error}
              </div>
            )}
            <Button
              data-testid={TID.loginSubmit}
              type="submit"
              disabled={loading}
              className="w-full bg-amber-400/20 border border-amber-300/80 text-white hover:bg-amber-400/40 font-semibold [text-shadow:0_1px_4px_rgba(0,0,0,0.9)]"
            >
              {loading ? "Signing in…" : "Sign In"}
            </Button>
          </form>
        </div>
        <div className="mt-6 text-xs text-white text-center font-medium [text-shadow:0_1px_6px_rgba(0,0,0,0.9)]">
          Multi-user environment. Your administrator can create accounts.
        </div>
      </div>
    </div>
  );
}
