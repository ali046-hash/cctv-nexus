import { useEffect, useState } from "react";
import { Navigate } from "react-router-dom";
import { BadgeCheck, DatabaseBackup, KeyRound, Mail, Monitor, Palette, ServerCog, Settings2 } from "lucide-react";
import { toast } from "sonner";
import api from "@/lib/api";
import { useAuth } from "@/contexts/AuthContext";
import PageHeader from "@/components/PageHeader";
import BackupPanel from "@/components/BackupPanel";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { DEFAULT_THEME, THEMES } from "@/theme/themes";

const LICENSE_STATUS = {
  valid: { label: "Geçerli", cls: "nx-badge-success" },
  expired: { label: "Süresi doldu", cls: "nx-badge-danger" },
  invalid: { label: "Geçersiz", cls: "nx-badge-danger" },
};

function Row({ label, children }) {
  return (
    <div className="grid grid-cols-[14rem_1fr] gap-4 py-3 border-b border-slate-100 last:border-0">
      <div className="text-[0.8rem] font-semibold text-slate-500">{label}</div>
      <div className="text-[0.88rem] text-slate-900 min-w-0 break-words">{children}</div>
    </div>
  );
}

function LicensePanel() {
  const [st, setSt] = useState(null);
  const [token, setToken] = useState("");
  const [busy, setBusy] = useState(false);
  const load = () => api.get("/license").then((r) => setSt(r.data)).catch(() => setSt(null));
  useEffect(() => { load(); }, []);
  const install = async () => {
    if (!token.trim()) return toast.error("Lisans anahtarını yapıştırın");
    setBusy(true);
    try {
      const { data } = await api.put("/license", { token: token.trim() });
      setSt(data);
      setToken("");
      toast.success("Lisans yüklendi");
    } catch (e) {
      toast.error(e.response?.data?.detail || "Lisans yüklenemedi");
    } finally {
      setBusy(false);
    }
  };
  const status = LICENSE_STATUS[st?.status] || { label: "Yüklenmedi", cls: "nx-badge-neutral" };
  return (
    <div className="grid grid-cols-[1.4fr_1fr] gap-5" data-testid="license-panel">
      <div className="nx-card p-6">
        <div className="flex items-center gap-3 mb-3">
          <span className="nx-icon-tile"><BadgeCheck /></span>
          <div>
            <div className="nx-eyebrow">Lisans durumu</div>
            <div className="mt-1"><span className={`nx-badge ${status.cls}`} data-testid="license-status">{status.label}</span></div>
          </div>
        </div>
        <Row label="Açıklama">{st?.message || "—"}</Row>
        <Row label="Lisans sahibi">{st?.customer || "—"}</Row>
        <Row label="Lisans no">{st?.license_id || "—"}</Row>
        <Row label="Özellikler">{st?.features?.length ? (st.features.includes("*") ? "Bütün modüller" : st.features.join(", ")) : "—"}</Row>
        <Row label="En fazla kullanıcı">{st?.max_users || "Sınırsız"}</Row>
        <Row label="Veriliş / bitiş">{(st?.issued_at || "—").slice(0, 10)} / {st?.expires_at ? st.expires_at.slice(0, 10) : "süresiz"}</Row>
        <Row label="Lisans denetimi">{st?.enforced ? "Açık" : "Kapalı (bütün modüller açık)"}</Row>
      </div>
      <div className="nx-card p-6 space-y-3">
        <div className="nx-eyebrow">Lisans anahtarı yükle</div>
        <p className="text-[0.82rem] text-slate-500">Size verilen lisans anahtarını buraya yapıştırın. Anahtar sunucuda doğrulanır; geçersiz anahtar kaydedilmez.</p>
        <Textarea rows={6} value={token} onChange={(e) => setToken(e.target.value)} placeholder="eyJ…" className="font-mono text-[0.75rem]" data-testid="license-token" />
        <Button onClick={install} disabled={busy} className="bg-slate-900 text-white hover:bg-slate-800 w-full" data-testid="license-install">
          <KeyRound className="w-4 h-4 mr-2" /> {busy ? "Doğrulanıyor…" : "Lisansı yükle"}
        </Button>
      </div>
    </div>
  );
}

function SystemInfo() {
  const { user } = useAuth();
  const [health, setHealth] = useState(null);
  const [mail, setMail] = useState(null);
  const [backup, setBackup] = useState(null);
  useEffect(() => {
    api.get("/").then((r) => setHealth(r.data)).catch(() => setHealth(null));
    api.get("/email/config").then((r) => setMail(r.data)).catch(() => setMail(null));
    api.get("/backups/server-status").then((r) => setBackup(r.data)).catch(() => setBackup(null));
  }, []);
  const theme = THEMES.find((t) => t.id === user?.theme);
  return (
    <div className="grid grid-cols-2 gap-5" data-testid="system-info">
      <div className="nx-card p-6">
        <div className="flex items-center gap-3 mb-2"><span className="nx-icon-tile"><ServerCog /></span><div className="nx-eyebrow">Sunucu</div></div>
        <Row label="Sürüm">{health?.version ? `CCTV NEXUS ${health.version}` : "—"}</Row>
        <Row label="Durum">{health?.status === "ok" ? <span className="nx-badge nx-badge-success">Çalışıyor</span> : <span className="nx-badge nx-badge-danger">Yanıt yok</span>}</Row>
        <Row label="Adres (bu tarayıcı)">{window.location.origin}</Row>
        <Row label="İnternet bağımlılığı">Yok: yazı tipleri, görseller ve bütün kütüphaneler sunucuyla birlikte gelir.</Row>
      </div>
      <div className="nx-card p-6">
        <div className="flex items-center gap-3 mb-2"><span className="nx-icon-tile"><Mail /></span><div className="nx-eyebrow">E-posta gönderimi</div></div>
        <Row label="Durum">{mail?.enabled ? <span className="nx-badge nx-badge-success">Açık</span> : <span className="nx-badge nx-badge-warning">Ayarlı değil</span>}</Row>
        <Row label="Yöntem">{mail?.transport === "smtp" ? "Yerel posta sunucusu (SMTP)" : mail?.transport === "resend" ? "Resend (internet gerekir)" : "—"}</Row>
        <Row label="Gönderen">{mail?.sender || "—"}</Row>
        {!mail?.enabled && mail?.problem && <Row label="Ne yapılmalı">{mail.problem}</Row>}
      </div>
      <div className="nx-card p-6">
        <div className="flex items-center gap-3 mb-2"><span className="nx-icon-tile"><DatabaseBackup /></span><div className="nx-eyebrow">Sunucu yedeği</div></div>
        <Row label="Son tam yedek">{backup?.last_full?.at ? new Date(backup.last_full.at).toLocaleString("tr-TR") : "—"}</Row>
        <Row label="Son artımlı yedek">{backup?.last_incremental?.at ? new Date(backup.last_incremental.at).toLocaleString("tr-TR") : "—"}</Row>
        <Row label="Uyarılar">
          {backup?.problems?.length
            ? <ul className="space-y-1">{backup.problems.map((p, i) => <li key={i} className="text-red-600">{p}</li>)}</ul>
            : <span className="nx-badge nx-badge-success">Sorun yok</span>}
        </Row>
      </div>
      <div className="nx-card p-6">
        <div className="flex items-center gap-3 mb-2"><span className="nx-icon-tile"><Palette /></span><div className="nx-eyebrow">Görünüm</div></div>
        <Row label="Sizin görünümünüz">{theme?.name || THEMES.find((t) => t.id === DEFAULT_THEME)?.name}</Row>
        <Row label="Görünüm seçimi">Sol alttaki "Gece Modu" / "Gündüz Modu" düğmesiyle; her kullanıcının kendi hesabına kaydedilir.</Row>
        <Row label="Ekranlar"><span className="inline-flex items-center gap-1.5"><Monitor className="w-4 h-4 text-slate-400" /> 1920×1080, 2560×1440, 3840×2160 ve dizüstü ekranları</span></Row>
      </div>
    </div>
  );
}

// Administration: server backups, licence and system information in one place
export default function SystemPage() {
  const { user } = useAuth();
  if (user && user.role !== "admin") return <Navigate to="/incidents" replace />;
  return (
    <div className="space-y-6" data-testid="system-page">
      <PageHeader icon={Settings2} eyebrow="Yönetim" title="Sistem" description="Sunucu yedekleri, lisans ve sistem bilgileri" />
      <Tabs defaultValue="backup">
        <TabsList>
          <TabsTrigger value="backup" data-testid="system-tab-backup">Yedekleme</TabsTrigger>
          <TabsTrigger value="license" data-testid="system-tab-license">Lisans</TabsTrigger>
          <TabsTrigger value="info" data-testid="system-tab-info">Sistem Ayarları</TabsTrigger>
        </TabsList>
        <TabsContent value="backup" className="mt-5"><BackupPanel /></TabsContent>
        <TabsContent value="license" className="mt-5"><LicensePanel /></TabsContent>
        <TabsContent value="info" className="mt-5"><SystemInfo /></TabsContent>
      </Tabs>
    </div>
  );
}
