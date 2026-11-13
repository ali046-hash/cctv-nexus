import { useCallback, useEffect, useState } from "react";
import api from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Card, CardContent } from "@/components/ui/card";
import { Trash2, UserPlus, Plus, KeyRound, LogOut, Users as UsersIcon } from "lucide-react";
import PasswordDialog, { PASSWORD_HINT, passwordProblem } from "@/components/PasswordDialog";
import { toast } from "sonner";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useAuth } from "@/contexts/AuthContext";
import { Navigate } from "react-router-dom";
import PageHeader from "@/components/PageHeader";
import ReportActions from "@/components/ReportActions";
import { DateRange, SearchBox, highlight, useDebounced } from "@/components/ListFilters";

export default function Users() {
  const { user } = useAuth();
  const [q, setQ] = useState("");
  const [range, setRange] = useState({ from: "", to: "" });
  const dq = useDebounced(q);
  const [users, setUsers] = useState([]);
  const [pwUser, setPwUser] = useState(null);
  const [form, setForm] = useState({ username: "", password: "", name: "", role: "user" });
  const [team, setTeam] = useState([]);
  const [newMember, setNewMember] = useState("");

  const load = () => api.get("/auth/users").then((r) => setUsers(r.data)).catch(() => setUsers([]));
  const loadTeam = () => api.get("/team-members").then((r) => setTeam(r.data)).catch(() => setTeam([]));
  useEffect(() => { load(); loadTeam(); }, []);

  const create = async (e) => {
    e.preventDefault();
    const problem = passwordProblem(form.password);
    if (problem) return toast.error(problem);
    try {
      await api.post("/auth/register", form);
      toast.success("User created");
      setForm({ username: "", password: "", name: "", role: "user" });
      load();
    } catch (e) {
      toast.error(e.response?.data?.detail || "Failed");
    }
  };

  const del = async (id) => {
    if (!window.confirm("Delete user?")) return;
    await api.delete(`/auth/users/${id}`);
    toast.success("Deleted");
    load();
  };

  // Ends every open session of the account at once (for your own account: all but this one)
  const endSessions = async (u) => {
    const self = u.id === user?.id;
    if (!window.confirm(self
      ? "Hesabınızın bu bilgisayar dışındaki bütün oturumları kapatılsın mı?"
      : `'${u.username}' hesabının bütün açık oturumları kapatılsın mı? Kullanıcı tekrar giriş yapmak zorunda kalır.`)) return;
    try {
      const { data } = await api.post(`/auth/users/${u.id}/revoke-sessions`);
      toast.success(`${data.revoked} oturum kapatıldı${data.kept_current ? " (bu oturum açık kaldı)" : ""}`);
    } catch (e) {
      toast.error(e.response?.data?.detail || "Oturumlar kapatılamadı");
    }
  };

  const addMember = async (e) => {
    e.preventDefault();
    const name = newMember.trim();
    if (!name) return;
    try {
      const r = await api.post("/team-members", { name });
      setTeam(r.data.team_members || []);
      setNewMember("");
      toast.success(`${name} eklendi`);
    } catch (e) {
      toast.error(e.response?.data?.detail || "Eklenemedi");
    }
  };

  const delMember = async (name) => {
    if (!window.confirm(`'${name}' listeden silinsin mi?`)) return;
    try {
      const r = await api.delete(`/team-members/${encodeURIComponent(name)}`);
      setTeam(r.data.team_members || []);
      toast.success("Silindi");
    } catch (e) {
      toast.error(e.response?.data?.detail || "Silinemedi");
    }
  };

  if (user && user.role !== "admin") return <Navigate to="/incidents" replace />;

  const qq = dq.trim().toLocaleLowerCase("tr-TR");
  const shown = users.filter((u) => {
    if (qq && !`${u.username} ${u.name || ""} ${u.role}`.toLocaleLowerCase("tr-TR").includes(qq)) return false;
    const day = (u.created_at || "").slice(0, 10);
    if (range.from && day < range.from) return false;
    if (range.to && day > range.to) return false;
    return true;
  });

  return (
    <div className="space-y-6">
      <PageHeader
        icon={UsersIcon}
        eyebrow="Yönetim · Hesaplar"
        title="Kullanıcılar"
        description={`Birden çok bilgisayardan aynı anda erişim için hesaplar. Yeni kullanıcı ilk girişte kendi şifresini belirler (${PASSWORD_HINT.toLowerCase()})`}
        filters={<>
          <SearchBox value={q} onChange={setQ} placeholder="Ara: kullanıcı adı, ad, rol…" testId="users-search" />
          <DateRange from={range.from} to={range.to} onChange={setRange} testId="users-dates" />
        </>}
        actions={<ReportActions kind="users" title="Kullanıcılar" filters={{ q: dq, ...range }} />}
      />
      <Card>
        <CardContent className="pt-6">
          <div className="nx-eyebrow mb-3">Yeni kullanıcı</div>
          <form onSubmit={create} className="grid grid-cols-1 md:grid-cols-5 gap-3 items-end">
            <div>
              <Label>Username</Label>
              <Input value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} required placeholder="e.g. john" />
            </div>
            <div>
              <Label>Geçici Şifre</Label>
              <Input type="text" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} required title={`${PASSWORD_HINT} Kullanıcı ilk girişte kendi şifresini belirler.`} />
            </div>
            <div>
              <Label>Full Name (optional)</Label>
              <Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="John Doe" />
            </div>
            <div>
              <Label>Role</Label>
              <Select value={form.role} onValueChange={(v) => setForm({ ...form, role: v })}>
                <SelectTrigger><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="user">user</SelectItem>
                  <SelectItem value="admin">admin</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <Button type="submit" className="bg-slate-900 text-white hover:bg-slate-800">
              <UserPlus className="w-4 h-4 mr-2" /> Add
            </Button>
          </form>
        </CardContent>
      </Card>

      <Card className="overflow-hidden">
        <CardContent className="p-0">
          <table className="w-full text-[0.86rem] nx-table">
            <thead>
              <tr>
                <th className="px-5 py-3.5 text-left">Kullanıcı adı</th>
                <th className="px-4 py-3.5 text-left">Ad</th>
                <th className="px-4 py-3.5 text-left">Rol</th>
                <th className="px-4 py-3.5 text-left">Oluşturulma</th>
                <th className="px-4 py-3.5 text-left">Modül Yetkileri</th>
                <th className="px-4 py-3.5"></th>
              </tr>
            </thead>
            <tbody>
              {shown.length === 0 && (
                <tr><td colSpan={6} className="py-12 text-center text-slate-500">Bu filtrelerle kullanıcı yok.</td></tr>
              )}
              {shown.map((u) => (
                <tr key={u.id} className="border-t border-slate-100">
                  <td className="px-5 py-3 font-mono font-semibold text-slate-900">{highlight(u.username, dq)}</td>
                  <td className="px-4 py-3 text-slate-700">{highlight(u.name, dq)}</td>
                  <td className="px-4 py-3">
                    <span className={`nx-badge ${u.role === "admin" ? "nx-badge-gold" : "nx-badge-neutral"} plain`}>
                      {u.role === "admin" ? "yönetici" : "kullanıcı"}
                    </span>
                  </td>
                  <td className="px-4 py-3 text-xs text-slate-500">{u.created_at?.slice(0, 10)}</td>
                  <td className="px-4 py-3">
                    <ModuleToggles user={u} onChange={load} />
                  </td>
                  <td className="px-4 py-3 text-right whitespace-nowrap">
                    <button onClick={() => endSessions(u)} className="text-slate-400 hover:text-violet-700 mr-3" title="Açık oturumları kapat" data-testid={`end-sessions-${u.username}`}>
                      <LogOut className="w-4 h-4" />
                    </button>
                    <button onClick={() => setPwUser(u)} className="text-slate-400 hover:text-slate-900 mr-3" title="Şifre sıfırla" data-testid={`reset-pw-${u.username}`}>
                      <KeyRound className="w-4 h-4" />
                    </button>
                    <button onClick={() => del(u.id)} className="text-slate-400 hover:text-red-600">
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </CardContent>
      </Card>

      {/* Surveillance Team Members management */}
      <div className="pt-4">
        <div className="nx-eyebrow">Yönetim</div>
        <h2 className="nx-title text-[1.4rem] mt-1">Surveillance Team Members</h2>
        <p className="text-[0.86rem] text-slate-500 mt-1">
          Yeni başlayan personeli ekleyin veya ayrılanları silin. Bu liste Incident formundaki &quot;Surveillance Team Member&quot; seçeneklerini doldurur.
        </p>
      </div>

      <Card className="border-slate-200">
        <CardContent className="pt-6">
          <form onSubmit={addMember} className="flex gap-3 items-end">
            <div className="flex-1 max-w-md">
              <Label>Yeni İsim / Kısaltma</Label>
              <Input
                data-testid="team-member-input"
                value={newMember}
                onChange={(e) => setNewMember(e.target.value)}
                placeholder="örn. E.S. veya SEVDA HANÇER"
              />
            </div>
            <Button type="submit" data-testid="team-member-add-btn" className="bg-slate-900 text-white hover:bg-slate-800">
              <Plus className="w-4 h-4 mr-2" /> Ekle
            </Button>
          </form>
        </CardContent>
      </Card>

      <Card className="border-slate-200">
        <CardContent className="pt-6">
          {team.length === 0 ? (
            <div className="text-sm text-slate-400">Henüz kayıt yok.</div>
          ) : (
            <div className="flex flex-wrap gap-2">
              {team.map((n) => (
                <span
                  key={n}
                  data-testid="team-member-chip"
                  className="inline-flex items-center gap-2 bg-slate-100 text-slate-800 px-3 py-1.5 rounded-full text-sm font-medium border border-slate-200"
                >
                  {n}
                  <button
                    type="button"
                    onClick={() => delMember(n)}
                    className="text-slate-400 hover:text-red-600"
                    title="Sil"
                    data-testid="team-member-delete"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </span>
              ))}
            </div>
          )}
        </CardContent>
      </Card>

      {/* ---- Lookup lists (admin-managed) ---- */}
      <div className="pt-4">
        <div className="nx-eyebrow">Yönetim</div>
        <h2 className="nx-title text-[1.4rem] mt-1">Liste Yönetimi</h2>
        <p className="text-[0.86rem] text-slate-500 mt-1">
          Incident ve Blacklist formlarındaki açılır listelere eleman ekleyip silebilirsiniz.
        </p>
      </div>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <LookupManager name="subjects" title="Incident · Subject" />
        <LookupManager name="locations" title="Incident · Location" />
        <LookupManager name="managers" title="Incident · Manager" />
        <LookupManager name="pit_bosses" title="Incident · Pitboss" />
        <LookupManager name="dealers" title="Incident · Dealer / Inspector" />
        <LookupManager name="incident_roles" title="Incident · Parties - Rol listesi" />
        <LookupManager name="blacklist_subjects" title="Blacklist · Subject" />
        <LookupManager name="blacklist_locations" title="Blacklist · Location" />
        <LookupManager name="blacklist_karar" title="Blacklist · Karar" />
        <LookupManager name="blacklist_talep_eden" title="Blacklist · Talep Eden" />
      </div>

      <PasswordDialog open={!!pwUser} onOpenChange={(o) => !o && setPwUser(null)} targetUser={pwUser} />
    </div>
  );
}

const MODULES = [
  ["incidents", "Incident"], ["cashcount", "Cash Count"], ["tipcount", "Tip Count"],
  ["cctvlog", "CCTV Log"], ["blacklist", "Blacklist"], ["dealer", "Dealer Değerlendirme"],
  ["manager", "Manager Takip"],
];

function ModuleToggles({ user, onChange }) {
  if (user.role === "admin") return <span className="text-xs text-slate-500">Tüm modüller (admin)</span>;
  const mods = user.modules || [];
  const toggle = async (m) => {
    const next = mods.includes(m) ? mods.filter((x) => x !== m) : [...mods, m];
    try {
      await api.put(`/auth/users/${user.id}/modules`, { modules: next });
      onChange();
    } catch (e) {
      toast.error(e.response?.data?.detail || "Kaydedilemedi");
    }
  };
  return (
    <div className="flex flex-wrap gap-1">
      {MODULES.map(([m, label]) => {
        const on = mods.includes(m);
        return (
          <button key={m} type="button" onClick={() => toggle(m)}
            data-testid={`mod-${user.username}-${m}`}
            className={`text-xs px-2 py-1 rounded border transition-colors ${on ? "bg-emerald-100 border-emerald-300 text-emerald-800" : "bg-slate-50 border-slate-200 text-slate-400 line-through"}`}>
            {label}
          </button>
        );
      })}
    </div>
  );
}

function LookupManager({ name, title }) {
  const [items, setItems] = useState([]);
  const [input, setInput] = useState("");
  const load = useCallback(() => api.get(`/lookups/${name}`).then((r) => setItems(r.data.items || [])), [name]);
  useEffect(() => { load(); }, [load]);
  const add = async (e) => {
    e.preventDefault();
    const v = input.trim();
    if (!v) return;
    try {
      const r = await api.post(`/lookups/${name}`, { value: v });
      setItems(r.data.items || []);
      setInput("");
      toast.success(`${v} eklendi`);
    } catch (err) {
      toast.error(err.response?.data?.detail || "Eklenemedi");
    }
  };
  const remove = async (v) => {
    if (!window.confirm(`'${v}' silinsin mi?`)) return;
    try {
      const r = await api.delete(`/lookups/${name}/${encodeURIComponent(v)}`);
      setItems(r.data.items || []);
    } catch (err) {
      toast.error(err.response?.data?.detail || "Silinemedi");
    }
  };
  return (
    <Card className="border-slate-200" data-testid={`lookup-${name}`}>
      <CardContent className="pt-5 space-y-3">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-700">{title}</h3>
          <span className="text-xs text-slate-400 tabular-nums">{items.length}</span>
        </div>
        <form onSubmit={add} className="flex gap-2">
          <Input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Yeni değer…"
            className="h-8 text-sm"
            data-testid={`lookup-${name}-input`}
          />
          <Button type="submit" size="sm" className="bg-slate-900 text-white hover:bg-slate-800" data-testid={`lookup-${name}-add`}>
            <Plus className="w-4 h-4" />
          </Button>
        </form>
        {items.length === 0 ? (
          <div className="text-xs text-slate-400 italic">Henüz kayıt yok.</div>
        ) : (
          <div className="flex flex-wrap gap-1.5 max-h-48 overflow-y-auto">
            {items.map((v) => (
              <span key={v} className="inline-flex items-center gap-1 bg-slate-100 text-slate-800 px-2 py-1 rounded text-xs border border-slate-200">
                {v}
                <button type="button" onClick={() => remove(v)} className="text-slate-400 hover:text-red-600" title="Sil" data-testid={`lookup-${name}-del`}>
                  <Trash2 className="w-3 h-3" />
                </button>
              </span>
            ))}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
