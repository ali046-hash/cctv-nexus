import { useState } from "react";
import api from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter } from "@/components/ui/dialog";
import { toast } from "sonner";

export const PASSWORD_HINT = "En az 8 karakter; en az bir harf ve bir rakam.";

// Mirrors the server-side rule so the user gets feedback before submitting
export function passwordProblem(pw) {
  if (pw.length < 8) return "Şifre en az 8 karakter olmalı";
  if (!/\p{L}/u.test(pw) || !/\d/.test(pw)) return "Şifre en az bir harf ve bir rakam içermeli";
  return "";
}

// Self mode (no targetUser): asks current + new password. Admin mode: sets a new password for targetUser.
// Forced mode: first login with a temporary password, the dialog cannot be dismissed.
export default function PasswordDialog({ open, onOpenChange, targetUser = null, forced = false, onChanged, onLogout }) {
  const [cur, setCur] = useState("");
  const [pw, setPw] = useState("");
  const [pw2, setPw2] = useState("");
  const [busy, setBusy] = useState(false);

  const reset = () => { setCur(""); setPw(""); setPw2(""); };
  const close = () => { reset(); onOpenChange(false); };
  const submit = async (e) => {
    e.preventDefault();
    const problem = passwordProblem(pw);
    if (problem) return toast.error(problem);
    if (pw !== pw2) return toast.error("Yeni şifreler aynı değil");
    setBusy(true);
    try {
      if (targetUser) {
        await api.put(`/auth/users/${targetUser.id}/password`, { new_password: pw });
        toast.success("Geçici şifre kaydedildi. Kullanıcı ilk girişte kendi şifresini belirleyecek.");
      } else {
        const r = await api.post("/auth/change-password", { current_password: cur, new_password: pw });
        if (r.data.token) localStorage.setItem("auth_token", r.data.token);
        onChanged?.(r.data.token);
        toast.success("Şifre değiştirildi");
      }
      if (forced) reset();
      else close();
    } catch (err) {
      toast.error(err.response?.data?.detail || "Şifre değiştirilemedi");
    } finally {
      setBusy(false);
    }
  };

  const onOpen = (o) => {
    if (forced) return;
    if (o) onOpenChange(true);
    else close();
  };

  return (
    <Dialog open={open} onOpenChange={onOpen}>
      <DialogContent
        className={`max-w-sm ${forced ? "[&>button]:hidden" : ""}`}
        onEscapeKeyDown={(e) => forced && e.preventDefault()}
        onPointerDownOutside={(e) => forced && e.preventDefault()}
        data-testid="password-dialog"
      >
        <DialogHeader>
          <DialogTitle>
            {targetUser ? `${targetUser.username} için yeni şifre` : forced ? "Yeni Şifre Belirleyin" : "Şifremi Değiştir"}
          </DialogTitle>
          <DialogDescription>
            {forced
              ? "Hesabınız geçici bir şifreyle açıldı. Devam etmek için kendi şifrenizi belirleyin."
              : targetUser
                ? "Kullanıcı bu geçici şifreyle girdiğinde kendi şifresini belirlemek zorunda olacak."
                : PASSWORD_HINT}
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="space-y-3">
          {!targetUser && (
            <div>
              <Label>{forced ? "Geçici Şifre" : "Mevcut Şifre"}</Label>
              <Input type="password" value={cur} onChange={(e) => setCur(e.target.value)} required autoComplete="current-password" data-testid="pw-current" />
            </div>
          )}
          <div>
            <Label>Yeni Şifre</Label>
            <Input type="password" value={pw} onChange={(e) => setPw(e.target.value)} required autoComplete="new-password" data-testid="pw-new" />
            {pw && passwordProblem(pw) && <p className="text-xs text-amber-600 mt-1">{passwordProblem(pw)}</p>}
          </div>
          <div>
            <Label>Yeni Şifre (tekrar)</Label>
            <Input type="password" value={pw2} onChange={(e) => setPw2(e.target.value)} required autoComplete="new-password" data-testid="pw-new2" />
          </div>
          <DialogFooter>
            {forced ? (
              <Button type="button" variant="outline" onClick={onLogout}>Çıkış Yap</Button>
            ) : (
              <Button type="button" variant="outline" onClick={close}>Vazgeç</Button>
            )}
            <Button type="submit" disabled={busy} className="bg-slate-900 text-white hover:bg-slate-800" data-testid="pw-submit">Kaydet</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
