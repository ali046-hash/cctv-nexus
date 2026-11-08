import { useState } from "react";
import api from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from "@/components/ui/dialog";
import { toast } from "sonner";

// Self mode (no targetUser): asks current + new password. Admin mode: sets a new password for targetUser.
export default function PasswordDialog({ open, onOpenChange, targetUser = null }) {
  const [cur, setCur] = useState("");
  const [pw, setPw] = useState("");
  const [pw2, setPw2] = useState("");
  const [busy, setBusy] = useState(false);

  const close = () => { setCur(""); setPw(""); setPw2(""); onOpenChange(false); };
  const submit = async (e) => {
    e.preventDefault();
    if (pw.length < 6) return toast.error("Yeni şifre en az 6 karakter olmalı");
    if (pw !== pw2) return toast.error("Yeni şifreler aynı değil");
    setBusy(true);
    try {
      if (targetUser) await api.put(`/auth/users/${targetUser.id}/password`, { new_password: pw });
      else {
        const r = await api.post("/auth/change-password", { current_password: cur, new_password: pw });
        if (r.data.token) localStorage.setItem("auth_token", r.data.token);
      }
      toast.success("Şifre değiştirildi");
      close();
    } catch (err) {
      toast.error(err.response?.data?.detail || "Şifre değiştirilemedi");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={(o) => (o ? onOpenChange(true) : close())}>
      <DialogContent className="max-w-sm" data-testid="password-dialog">
        <DialogHeader>
          <DialogTitle>{targetUser ? `${targetUser.username} için yeni şifre` : "Şifremi Değiştir"}</DialogTitle>
        </DialogHeader>
        <form onSubmit={submit} className="space-y-3">
          {!targetUser && (
            <div>
              <Label>Mevcut Şifre</Label>
              <Input type="password" value={cur} onChange={(e) => setCur(e.target.value)} required data-testid="pw-current" />
            </div>
          )}
          <div>
            <Label>Yeni Şifre</Label>
            <Input type="password" value={pw} onChange={(e) => setPw(e.target.value)} required data-testid="pw-new" />
          </div>
          <div>
            <Label>Yeni Şifre (tekrar)</Label>
            <Input type="password" value={pw2} onChange={(e) => setPw2(e.target.value)} required data-testid="pw-new2" />
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={close}>Vazgeç</Button>
            <Button type="submit" disabled={busy} className="bg-slate-900 text-white hover:bg-slate-800" data-testid="pw-submit">Kaydet</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
