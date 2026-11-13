import { useEffect, useState } from "react";
import { AlertCircle, FileText, Send } from "lucide-react";
import { toast } from "sonner";
import api from "@/lib/api";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";

const split = (s) => s.split(/[,;\s]+/).map((x) => x.trim()).filter(Boolean);

// Sends the screen's report as a PDF attachment; recipient, subject and message are editable.
export default function ReportEmailDialog({ open, onOpenChange, kind, title, filters, summary }) {
  const [config, setConfig] = useState(null);
  const [to, setTo] = useState("");
  const [cc, setCc] = useState("");
  const [subject, setSubject] = useState("");
  const [message, setMessage] = useState("");
  const [sending, setSending] = useState(false);

  useEffect(() => {
    if (!open) return;
    setSubject(`CCTV NEXUS · ${title}${summary ? ` (${summary})` : ""}`);
    setMessage(`Merhaba,\n\n${title} raporu ektedir${summary ? ` (${summary})` : ""}.\n\nCCTV NEXUS`);
    api.get("/email/config").then((r) => setConfig(r.data)).catch(() => setConfig({ enabled: false }));
  }, [open, title, summary]);

  const send = async () => {
    const toList = split(to);
    if (!toList.length) return toast.error("En az bir alıcı girin");
    setSending(true);
    try {
      const f = {};
      if (filters.q && filters.q.trim().length >= 2) f.q = filters.q.trim();
      if (filters.from) f.date_from = filters.from;
      if (filters.to) f.date_to = filters.to;
      if (filters.month) f.month = filters.month;
      if (filters.year) f.year = filters.year;
      if (filters.category) f.category = filters.category;
      const { data } = await api.post(`/reports/${kind}/email`, { to: toList, cc: split(cc), subject, message, filters: f });
      toast.success(`Rapor gönderildi (${toList.length} alıcı) · ${data.attachment}`);
      onOpenChange(false);
      setTo("");
      setCc("");
    } catch (e) {
      const d = e.response?.data?.detail;
      toast.error(Array.isArray(d) ? "Alıcı adreslerini kontrol edin" : d || "E-posta gönderilemedi");
    } finally {
      setSending(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-2xl" data-testid="report-email-dialog">
        <DialogHeader>
          <DialogTitle>Raporu e-postayla gönder</DialogTitle>
        </DialogHeader>
        {config && !config.enabled && (
          <div className="flex items-start gap-2 p-3 rounded-lg bg-amber-50 border border-amber-200 text-amber-900 text-sm" data-testid="mail-not-configured">
            <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" />
            <div>{config.problem || "E-posta gönderimi ayarlı değil."} PDF'i indirip elle gönderebilirsiniz.</div>
          </div>
        )}
        <div className="flex items-center gap-3 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2.5 text-sm">
          <FileText className="w-5 h-5 text-amber-600 shrink-0" />
          <div className="min-w-0">
            <div className="font-semibold text-slate-900 truncate">{title}</div>
            <div className="text-xs text-slate-500">PDF otomatik eklenir · {summary || "bütün kayıtlar"}</div>
          </div>
        </div>
        <div className="space-y-3">
          <div>
            <Label htmlFor="rep-to">Alıcı <span className="text-red-500">*</span></Label>
            <Input id="rep-to" data-testid="report-email-to" value={to} onChange={(e) => setTo(e.target.value)} placeholder="mudur@casino.local, guvenlik@casino.local" />
            <div className="text-xs text-slate-500 mt-1">Birden çok adresi virgülle ayırın.</div>
          </div>
          <div>
            <Label htmlFor="rep-cc">Bilgi (CC)</Label>
            <Input id="rep-cc" value={cc} onChange={(e) => setCc(e.target.value)} />
          </div>
          <div>
            <Label htmlFor="rep-subject">Konu</Label>
            <Input id="rep-subject" data-testid="report-email-subject" value={subject} onChange={(e) => setSubject(e.target.value)} maxLength={200} />
          </div>
          <div>
            <Label htmlFor="rep-msg">Mesaj</Label>
            <Textarea id="rep-msg" rows={7} value={message} onChange={(e) => setMessage(e.target.value)} maxLength={5000} />
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)} disabled={sending}>Vazgeç</Button>
          <Button data-testid="report-email-send" onClick={send} disabled={sending || !config?.enabled} className="bg-slate-900 text-white hover:bg-slate-800">
            <Send className="w-4 h-4 mr-2" /> {sending ? "Gönderiliyor…" : "Gönder"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
