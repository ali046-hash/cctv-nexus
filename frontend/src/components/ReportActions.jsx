import { useState } from "react";
import { FileDown, Mail } from "lucide-react";
import { toast } from "sonner";
import api from "@/lib/api";
import { Button } from "@/components/ui/button";
import ReportEmailDialog from "@/components/ReportEmailDialog";
import { describeFilters, filterParams } from "@/components/ListFilters";

// "PDF indir" and "E-posta ile gönder" for a list screen: the report holds exactly the records the
// screen shows for the current filters. The server checks the module permission again.
export default function ReportActions({ kind, filters = {}, title, extra = {}, disabled = false, emailOnly = false }) {
  const [busy, setBusy] = useState(false);
  const [mailOpen, setMailOpen] = useState(false);
  const params = filterParams({ ...filters, ...extra });

  const download = async () => {
    setBusy(true);
    try {
      const r = await api.get(`/reports/${kind}/pdf?${params.toString()}`, { responseType: "blob" });
      const name = (r.headers["content-disposition"] || "").match(/filename="([^"]+)"/)?.[1] || `${kind}.pdf`;
      const url = URL.createObjectURL(r.data);
      const a = document.createElement("a");
      a.href = url;
      a.download = name;
      a.click();
      URL.revokeObjectURL(url);
      toast.success("PDF raporu indirildi");
    } catch (e) {
      let detail = "PDF oluşturulamadı";
      try { detail = JSON.parse(await e.response.data.text()).detail || detail; } catch { /* not JSON */ }
      toast.error(detail);
    } finally {
      setBusy(false);
    }
  };

  const summary = describeFilters({ ...filters, month: extra.month });
  return (
    <>
      {!emailOnly && (
        <Button variant="outline" size="sm" onClick={download} disabled={busy || disabled} data-testid={`report-pdf-${kind}`}>
          <FileDown className="w-4 h-4 mr-2" /> {busy ? "Hazırlanıyor…" : "PDF indir"}
        </Button>
      )}
      <Button variant="outline" size="sm" onClick={() => setMailOpen(true)} disabled={disabled} data-testid={`report-email-${kind}`}>
        <Mail className="w-4 h-4 mr-2" /> E-posta ile gönder
      </Button>
      <ReportEmailDialog open={mailOpen} onOpenChange={setMailOpen} kind={kind} title={title}
                         filters={{ ...filters, ...extra }} summary={summary} />
    </>
  );
}
