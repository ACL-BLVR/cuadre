import { useEffect, useState, type ChangeEvent } from "react";
import { FileUp, ShieldCheck } from "lucide-react";
import { StatusBadge } from "../components/StatusBadge";
import { api } from "../lib/api";
import { formatDateTime } from "../lib/format";
import type { AuditEvent, ExtractionStatus, InvoiceExtractionRecord } from "../lib/types";

export function AuditLogView() {
  const [events, setEvents] = useState<AuditEvent[]>([]);

  useEffect(() => {
    api.auditLog().then(setEvents).catch(() => {});
  }, []);

  return (
    <div className="space-y-5">
      <div className="border-b border-line pb-4">
        <div className="flex items-center gap-2">
          <ShieldCheck className="w-4 h-4 text-forest-700" />
          <h1 className="text-xl font-semibold tracking-tight">Immutable Audit Log</h1>
        </div>
        <p className="text-sm text-muted mt-0.5">
          Append-only record of every import, reconciliation run, match approval, rejection, and
          write-off.
        </p>
      </div>

      <div className="bg-surface border border-line rounded-lg overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-canvas text-[11px] uppercase tracking-wider text-muted border-b border-line">
              <tr>
                <th className="text-left px-4 py-2.5 font-medium">Timestamp</th>
                <th className="text-left px-3 py-2.5 font-medium">Actor</th>
                <th className="text-left px-3 py-2.5 font-medium">Action</th>
                <th className="text-left px-3 py-2.5 font-medium">Entity</th>
                <th className="text-left px-4 py-2.5 font-medium">Note / Details</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {events.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-4 py-8 text-center text-xs text-muted">
                    No audit events logged yet.
                  </td>
                </tr>
              ) : (
                events.map((ev) => (
                  <tr key={ev.id} className="hover:bg-canvas/50">
                    <td className="px-4 py-2 num text-xs text-muted whitespace-nowrap">
                      {formatDateTime(ev.created_at)}
                    </td>
                    <td className="px-3 py-2 text-xs">{ev.actor_email}</td>
                    <td className="px-3 py-2 font-mono text-[11px] font-medium text-ink">
                      {ev.action}
                    </td>
                    <td className="px-3 py-2 num text-[11px] text-muted">
                      {ev.entity_type}:{ev.entity_id.slice(0, 8)}
                    </td>
                    <td className="px-4 py-2 font-mono text-[11px] text-muted max-w-md whitespace-normal break-words">
                      {ev.note || (ev.after_state ? JSON.stringify(ev.after_state) : "—")}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

export function InvoiceExtractView() {
  const [status, setStatus] = useState<ExtractionStatus | null>(null);
  const [records, setRecords] = useState<InvoiceExtractionRecord[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function refresh() {
    const [s, r] = await Promise.all([api.extractionStatus(), api.listExtractions()]);
    setStatus(s);
    setRecords(r);
  }

  useEffect(() => {
    refresh().catch(() => {});
  }, []);

  async function onUpload(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setBusy(true);
    setError(null);
    try {
      await api.extractInvoice(file);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Extraction failed.");
    } finally {
      setBusy(false);
    }
  }

  async function postToLedger(rec: InvoiceExtractionRecord) {
    setBusy(true);
    try {
      await api.postExtraction(rec.id, {
        vendor_name: rec.extracted.vendor_name,
        invoice_number: rec.extracted.invoice_number,
        invoice_date: rec.extracted.invoice_date,
        currency: rec.extracted.currency,
        total_amount: rec.extracted.total_amount,
        direction: rec.extracted.direction,
        entry_side: "LEFT_EXPECTED",
        description: rec.extracted.notes,
      });
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not post entry.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-5">
      <div className="border-b border-line pb-4">
        <h1 className="text-xl font-semibold tracking-tight">Invoice PDF Extractor (Optional)</h1>
        <p className="text-sm text-muted mt-0.5">
          Uses the Gemini API to parse structured JSON from PDF/image invoices with mandatory human
          review before posting to the ledger.
        </p>
      </div>

      {status && !status.enabled && (
        <div className="p-4 rounded-lg border border-line bg-surface text-sm text-muted">
          <p className="font-medium text-ink">Disabled in this environment</p>
          <p className="text-xs mt-1">{status.reason}</p>
        </div>
      )}

      {error && (
        <div className="p-3 rounded border border-red-200 bg-red-50 text-xs text-red-800">{error}</div>
      )}

      {status?.enabled && (
        <label className="block bg-surface border border-dashed border-slate-300 hover:border-forest-700 rounded-lg p-8 text-center cursor-pointer">
          <input type="file" accept="application/pdf,image/*" onChange={onUpload} className="hidden" />
          <FileUp className="w-5 h-5 text-muted mx-auto mb-2" />
          <p className="text-sm font-medium">
            {busy ? "Extracting structured fields..." : "Upload a PDF or invoice image"}
          </p>
          <p className="text-xs text-muted mt-1">Model: {status.model}</p>
        </label>
      )}

      <div className="space-y-3">
        {records.map((r) => (
          <div key={r.id} className="bg-surface border border-line rounded-lg p-4 space-y-2">
            <div className="flex items-center justify-between">
              <p className="text-sm font-semibold">{r.filename}</p>
              <StatusBadge value={r.status} />
            </div>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs pt-1">
              <div>
                <p className="text-muted">Vendor</p>
                <p className="font-medium">{r.extracted.vendor_name || "—"}</p>
              </div>
              <div>
                <p className="text-muted">Invoice #</p>
                <p className="num font-medium">{r.extracted.invoice_number || "—"}</p>
              </div>
              <div>
                <p className="text-muted">Date</p>
                <p className="num font-medium">{r.extracted.invoice_date || "—"}</p>
              </div>
              <div>
                <p className="text-muted">Total</p>
                <p className="num font-medium">
                  {r.extracted.currency} {r.extracted.total_amount}
                </p>
              </div>
            </div>
            {r.confidence_notes.length > 0 && (
              <p className="text-xs text-amber-800 bg-amber-50 border border-amber-200 rounded p-2">
                Warnings: {r.confidence_notes.join(" · ")}
              </p>
            )}
            {r.status === "EXTRACTED" && (
              <button
                disabled={busy}
                onClick={() => postToLedger(r)}
                className="h-8 px-3 rounded bg-forest-700 hover:bg-forest-800 text-white text-xs font-medium"
              >
                Confirm &amp; Post to Ledger
              </button>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
