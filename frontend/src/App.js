import "@/App.css";
import { BrowserRouter, Routes, Route, Navigate } from "react-router-dom";
import { AuthProvider } from "@/contexts/AuthContext";
import ProtectedRoute from "@/components/ProtectedRoute";
import Layout from "@/components/Layout";
import Login from "@/pages/Login";
import Incidents from "@/pages/Incidents";
import IncidentForm from "@/pages/IncidentForm";
import CashCount from "@/pages/CashCount";
import CashCountForm from "@/pages/CashCountForm";
import TipCount from "@/pages/TipCount";
import TipCountForm from "@/pages/TipCountForm";
import CctvLog from "@/pages/CctvLog";
import CctvDashboard from "@/pages/CctvDashboard";
import Blacklist from "@/pages/Blacklist";
import BlacklistForm from "@/pages/BlacklistForm";
import Users from "@/pages/Users";
import IncidentStats from "@/pages/IncidentStats";
import VisitorTrend from "@/pages/VisitorTrend";
import AuditLog from "@/pages/AuditLog";
import DealerEvals from "@/pages/DealerEvals";
import DealerEvalForm from "@/pages/DealerEvalForm";
import ManagerTrack from "@/pages/ManagerTrack";
import Notes from "@/pages/Notes";
import SystemPage from "@/pages/SystemPage";
import { Toaster } from "@/components/ui/sonner";

function Protected({ children }) {
  return (
    <ProtectedRoute>
      <Layout>{children}</Layout>
    </ProtectedRoute>
  );
}

function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route path="/" element={<Navigate to="/incidents" replace />} />
          <Route path="/incidents" element={<Protected><Incidents /></Protected>} />
          <Route path="/incidents/new" element={<Protected><IncidentForm /></Protected>} />
          <Route path="/incidents/:id" element={<Protected><IncidentForm /></Protected>} />
          <Route path="/cash-count" element={<Protected><CashCount /></Protected>} />
          <Route path="/cash-count/new" element={<Protected><CashCountForm /></Protected>} />
          <Route path="/cash-count/:id" element={<Protected><CashCountForm /></Protected>} />
          <Route path="/tip-count" element={<Protected><TipCount /></Protected>} />
          <Route path="/tip-count/new" element={<Protected><TipCountForm /></Protected>} />
          <Route path="/tip-count/:id" element={<Protected><TipCountForm /></Protected>} />
          <Route path="/cctv-log" element={<Protected><CctvDashboard /></Protected>} />
          <Route path="/cctv-log/notlarim" element={<Protected><Notes /></Protected>} />
          <Route path="/cctv-log/:category" element={<Protected><CctvLog /></Protected>} />
          <Route path="/blacklist" element={<Protected><Blacklist /></Protected>} />
          <Route path="/blacklist/:id" element={<Protected><BlacklistForm /></Protected>} />
          <Route path="/users" element={<Protected><Users /></Protected>} />
          <Route path="/stats" element={<Protected><IncidentStats /></Protected>} />
          <Route path="/visitors" element={<Protected><VisitorTrend /></Protected>} />
          <Route path="/audit" element={<Protected><AuditLog /></Protected>} />
          <Route path="/dealer-eval" element={<Protected><DealerEvals /></Protected>} />
          <Route path="/dealer-eval/new" element={<Protected><DealerEvalForm /></Protected>} />
          <Route path="/dealer-eval/:id" element={<Protected><DealerEvalForm /></Protected>} />
          <Route path="/manager-takip" element={<Protected><ManagerTrack /></Protected>} />
          <Route path="/system" element={<Protected><SystemPage /></Protected>} />
          <Route path="*" element={<Navigate to="/incidents" replace />} />
        </Routes>
      </BrowserRouter>
      <Toaster position="bottom-right" richColors />
    </AuthProvider>
  );
}

export default App;
