import { useAuth } from "@/contexts/AuthContext";
import { Navigate } from "react-router-dom";
import PasswordDialog from "@/components/PasswordDialog";

export default function ProtectedRoute({ children }) {
  const { user, logout, passwordChanged } = useAuth();
  if (user === null) {
    return (
      <div className="min-h-screen flex items-center justify-center text-slate-500">
        Loading…
      </div>
    );
  }
  if (!user) return <Navigate to="/login" replace />;
  if (user.must_change_password) {
    return (
      <div className="min-h-screen bg-slate-100">
        <PasswordDialog open forced onOpenChange={() => {}} onChanged={passwordChanged} onLogout={logout} />
      </div>
    );
  }
  return children;
}
