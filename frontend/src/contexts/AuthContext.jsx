import { createContext, useCallback, useContext, useEffect, useState } from "react";
import api, { formatErr } from "@/lib/api";
import { applyTheme } from "@/theme/themes";

const AuthCtx = createContext(null);

export const AuthProvider = ({ children }) => {
  const [user, setUser] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!localStorage.getItem("auth_token")) {
      setUser(false);
      return undefined;
    }
    let mounted = true;
    api
      .get("/auth/me")
      .then((r) => {
        if (!mounted) return;
        applyTheme(r.data.theme);
        setUser(r.data);
      })
      .catch(() => mounted && setUser(false));
    return () => {
      mounted = false;
    };
  }, []);

  const login = async (username, password) => {
    setError("");
    try {
      const { data } = await api.post("/auth/login", { username, password });
      if (data.token) localStorage.setItem("auth_token", data.token);
      applyTheme(data.theme);
      setUser(data);
      return true;
    } catch (e) {
      setError(formatErr(e.response?.data?.detail) || e.message);
      return false;
    }
  };

  const logout = async () => {
    try {
      await api.post("/auth/logout");
    } catch {}
    localStorage.removeItem("auth_token");
    setUser(false);
  };

  // Called after the mandatory first-login password change succeeds
  const passwordChanged = (token) => {
    if (token) localStorage.setItem("auth_token", token);
    setUser((u) => (u ? { ...u, must_change_password: false } : u));
  };

  // The theme follows the account: chosen here, the same on every PC the user signs in on
  const setTheme = useCallback(async (theme) => {
    const applied = applyTheme(theme);
    setUser((u) => (u ? { ...u, theme: applied } : u));
    try {
      await api.put("/auth/preferences", { theme: applied });
      return true;
    } catch {
      return false;
    }
  }, []);

  return (
    <AuthCtx.Provider value={{ user, login, logout, passwordChanged, error, setTheme }}>
      {children}
    </AuthCtx.Provider>
  );
};

export const useAuth = () => useContext(AuthCtx);
