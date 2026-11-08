import { useState, useEffect } from "react";
import api from "@/lib/api";
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { Checkbox } from "@/components/ui/checkbox";
import { Send, AlertCircle } from "lucide-react";
import { toast } from "sonner";

export default function SendEmailDialog({
  open, onOpenChange,
  defaultSubject, defaultBody,
  kind, recordId,
}) {
  const [config, setConfig] = useState(null);
  const [to, setTo] = useState("");
  const [cc, setCc] = useState("");
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [attach, setAttach] = useState(true);
  const [sending, setSending] = useState(false);

  useEffect(() => {
    if (open) {
      setSubject(defaultSubject || "");
      setBody(defaultBody || "");
      api.get("/email/config").then((r) => setConfig(r.data)).catch(() => setConfig({ enabled: false }));
    }
  }, [open, defaultSubject, defaultBody]);

  const send = async () => {
    const toList = to.split(/[,;\s]+/).map((s) => s.trim()).filter(Boolean);
    const ccList = cc.split(/[,;\s]+/).map((s) => s.trim()).filter(Boolean);
    if (toList.length === 0) {
      toast.error("Enter at least one recipient");
      return;
    }
    setSending(true);
    try {
      await api.post("/email/send", {
        to: toList,
        cc: ccList,
        subject,
        body,
        kind: attach ? kind : null,
        record_id: attach ? recordId : null,
      });
      toast.success(`Mail sent (${toList.length} recipients)`);
      onOpenChange(false);
      setTo("");
      setCc("");
    } catch (e) {
      toast.error(e.response?.data?.detail || "Failed to send mail");
    } finally {
      setSending(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-2xl" data-testid="email-dialog">
        <DialogHeader>
          <DialogTitle>Send Email</DialogTitle>
        </DialogHeader>

        {config && !config.enabled && (
          <div className="flex items-start gap-2 p-3 rounded bg-amber-50 border border-amber-200 text-amber-900 text-sm">
            <AlertCircle className="w-4 h-4 mt-0.5 flex-shrink-0" />
            <div>
              <div className="font-medium">Email service not configured yet</div>
              <div className="text-xs mt-1">
                Your administrator must configure the Resend API key <code className="bg-amber-100 px-1 rounded">RESEND_API_KEY</code> in the backend
                before mails can be sent. For now use <strong>"Copy"</strong> or{" "}
                <strong>"Mailto"</strong> (mailto) buttons.
              </div>
            </div>
          </div>
        )}

        {config && config.enabled && (
          <div className="text-xs text-slate-500">
            Sender: <span className="font-mono">{config.sender}</span>
          </div>
        )}

        <div className="space-y-3">
          <div>
            <Label htmlFor="email-to">To <span className="text-red-500">*</span></Label>
            <Input
              id="email-to"
              data-testid="email-to-input"
              placeholder="ali@example.com, veli@example.com"
              value={to}
              onChange={(e) => setTo(e.target.value)}
            />
            <div className="text-xs text-slate-500 mt-1">Separate multiple with comma</div>
          </div>
          <div>
            <Label htmlFor="email-cc">CC (optional)</Label>
            <Input
              id="email-cc"
              data-testid="email-cc-input"
              placeholder="manager@example.com"
              value={cc}
              onChange={(e) => setCc(e.target.value)}
            />
          </div>
          <div>
            <Label htmlFor="email-subject">Subject</Label>
            <Input
              id="email-subject"
              data-testid="email-subject-input"
              value={subject}
              onChange={(e) => setSubject(e.target.value)}
            />
          </div>
          <div>
            <Label htmlFor="email-body">Body</Label>
            <Textarea
              id="email-body"
              data-testid="email-body-input"
              rows={12}
              className="text-sm leading-relaxed"
              value={body}
              onChange={(e) => setBody(e.target.value)}
            />
          </div>
          {recordId && kind && (
            <div className="flex items-center gap-2">
              <Checkbox
                id="email-attach"
                checked={attach}
                onCheckedChange={(v) => setAttach(!!v)}
                data-testid="email-attach-checkbox"
              />
              <Label htmlFor="email-attach" className="text-sm font-normal cursor-pointer">
                Attach PDF file
              </Label>
            </div>
          )}
        </div>

        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)} disabled={sending}>
            Cancel
          </Button>
          <Button
            data-testid="email-send-btn"
            onClick={send}
            disabled={sending || !config?.enabled}
            className="bg-slate-900 text-white hover:bg-slate-800"
          >
            <Send className="w-4 h-4 mr-2" />
            {sending ? "Sending…" : "Send"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
