import { useEffect, useState, type ChangeEvent } from "react";
import { Download, FileSpreadsheet, Upload } from "lucide-react";
import { StatusBadge } from "../components/StatusBadge";
import { api } from "../lib/api";
import type { EntrySide, ImportBatch, SourceAccount, SpreadsheetPreview } from "../lib/types";

const TARGET_FIELDS: Array<{ key: string; label: string; required?: boolean }> = [
  { key: "txn_date", label: "Transaction Date", required: true },
  { key: "amount", label: "Amount", required: true },
  { key: "currency", label: "Currency" },
  { key: "external_ref", label: "Invoice / Ref ID" },
  { key: "counterparty", label: "Counterparty" },
  { key: "description", label: "Description / Memo" },
  { key: "fee_reported", label: "Reported Fee" },
  { key: "direction", label: "Direction (In/Out)" },
];

export function ImportWizardView() {
  const [accounts, setAccounts] = useState<SourceAccount[]>([]);
  const [batches, setBatches] = useState<ImportBatch[]>([]);
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<SpreadsheetPreview | null>(null);
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [entrySide, setEntrySide] = useState<EntrySide>("LEFT_EXPECTED");
  const [accountId, setAccountId] = useState<string>("");
  const [dayFirst, setDayFirst] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function loadMeta() {
    const [a, b] = await Promise.all([api.accounts(), api.listImports()]);
    setAccounts(a);
    setBatches(b);
  }

  useEffect(() => {
    loadMeta();
  }, []);

  async function handleFileChange(e: ChangeEvent<HTMLInputElement>) {
    const picked = e.target.files?.[0];
    if (!picked) return;
    setError(null);
    setFile(picked);
    setBusy(true);
    try {
      const prev = await api.previewImport(picked);
      setPreview(prev);
      setMapping(prev.suggested_mapping);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not inspect spreadsheet.");
      setPreview(null);
    } finally {
      setBusy(false);
    }
  }

  async function handleCommit() {
    if (!file || !preview) return;
    if (!mapping.txn_date || !mapping.amount) {
      setError("Map both Transaction Date and Amount before importing.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const batch = await api.submitImport({
        file,
        entrySide,
        mapping,
        sourceAccountId: accountId || undefined,
        headerRowIndex: preview.header_row_index,
        sheetName: preview.selected_sheet,
        dayFirst,
      });
      // Poll briefly until ARQ worker finishes
      let latest = batch;
      for (let i = 0; i < 15; i++) {
        if (latest.status === "COMPLETED" || latest.status === "FAILED") break;
        await new Promise((r) => setTimeout(r, 600));
        latest = await api.getImport(batch.id);
      }
      setFile(null);
      setPreview(null);
      await loadMeta();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Import failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4 border-b border-line pb-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Import Statements &amp; Invoices</h1>
          <p className="text-sm text-muted mt-0.5">
            Upload messy .csv or .xlsx exports. Header offsets, US/EU decimals, and duplicate rows
            are handled asynchronously via ARQ workers.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-xs shrink-0">
          <a
            href={api.sampleUrl("invoices.csv")}
            className="h-8 px-3 rounded border border-line bg-surface hover:border-ink inline-flex items-center gap-1.5 whitespace-nowrap"
          >
            <Download className="w-3 h-3 shrink-0" /> Sample Dirty Invoices
          </a>
          <a
            href={api.sampleUrl("bank.csv")}
            className="h-8 px-3 rounded border border-line bg-surface hover:border-ink inline-flex items-center gap-1.5 whitespace-nowrap"
          >
            <Download className="w-3 h-3 shrink-0" /> Sample Bank CSV
          </a>
        </div>
      </div>

      {error && (
        <div className="p-3 rounded border border-red-200 bg-red-50 text-xs text-red-800">
          {error}
        </div>
      )}

      {/* Upload dropbox */}
      {!preview && (
        <label className="block bg-surface border border-dashed border-slate-300 hover:border-forest-700 rounded-lg p-10 text-center cursor-pointer transition-colors">
          <input type="file" accept=".csv,.xlsx,.xlsm" onChange={handleFileChange} className="hidden" />
          <Upload className="w-6 h-6 text-muted mx-auto mb-2" />
          <p className="text-sm font-medium text-ink">
            {busy ? "Inspecting spreadsheet..." : "Select a CSV or Excel (.xlsx) file to preview"}
          </p>
          <p className="text-xs text-muted mt-1">
            Up to 25 MB · Re-uploading identical files safely skips duplicate rows via SHA-256
          </p>
        </label>
      )}

      {/* Mapping Wizard */}
      {preview && (
        <div className="bg-surface border border-line rounded-lg p-5 space-y-5">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line pb-3">
            <div className="flex items-center gap-2.5">
              <FileSpreadsheet className="w-4 h-4 text-forest-700" />
              <div>
                <p className="text-sm font-semibold">{preview.filename}</p>
                <p className="text-xs text-muted num">
                  Detected header at row {preview.header_row_index + 1} · ~
                  {preview.total_rows_estimate} data rows
                </p>
              </div>
            </div>
            <button
              onClick={() => {
                setPreview(null);
                setFile(null);
              }}
              className="text-xs text-muted hover:text-ink"
            >
              Choose another file
            </button>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div className="space-y-1">
              <label className="block text-xs font-medium text-muted">Ledger side</label>
              <select
                value={entrySide}
                onChange={(e) => setEntrySide(e.target.value as EntrySide)}
                className="w-full h-9 px-2.5 text-sm rounded border border-line bg-canvas/40"
              >
                <option value="LEFT_EXPECTED">Expected (Invoices / Orders)</option>
                <option value="RIGHT_SETTLED">Settled (Bank / Processor Payouts)</option>
              </select>
            </div>
            <div className="space-y-1">
              <label className="block text-xs font-medium text-muted">Source account</label>
              <select
                value={accountId}
                onChange={(e) => setAccountId(e.target.value)}
                className="w-full h-9 px-2.5 text-sm rounded border border-line bg-canvas/40"
              >
                <option value="">Default / Unassigned</option>
                {accounts.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name} ({a.currency})
                  </option>
                ))}
              </select>
            </div>
            <label className="flex items-center gap-2 pt-5 text-xs text-ink cursor-pointer">
              <input
                type="checkbox"
                checked={dayFirst}
                onChange={(e) => setDayFirst(e.target.checked)}
                className="rounded border-line"
              />
              <span>Ambiguous slash dates are DD/MM/YYYY (EU/LatAm)</span>
            </label>
          </div>

          {/* Column mapping grid */}
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            {TARGET_FIELDS.map((f) => (
              <div key={f.key} className="space-y-1">
                <label className="block text-xs font-medium text-muted">
                  {f.label} {f.required && <span className="text-red-700">*</span>}
                </label>
                <select
                  value={mapping[f.key] || ""}
                  onChange={(e) => setMapping({ ...mapping, [f.key]: e.target.value })}
                  className="w-full h-8 px-2 text-xs rounded border border-line bg-surface"
                >
                  <option value="">— skip —</option>
                  {preview.headers.map((h) => (
                    <option key={h} value={h}>
                      {h}
                    </option>
                  ))}
                </select>
              </div>
            ))}
          </div>

          {/* Preview rows */}
          <div className="overflow-x-auto border border-line rounded">
            <table className="w-full text-xs">
              <thead className="bg-canvas text-muted border-b border-line">
                <tr>
                  {preview.headers.map((h) => (
                    <th key={h} className="text-left px-3 py-2 font-medium whitespace-nowrap">
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {preview.preview_rows.slice(0, 5).map((row, rIdx) => (
                  <tr key={rIdx}>
                    {row.map((cell, cIdx) => (
                      <td key={cIdx} className="px-3 py-1.5 whitespace-nowrap num text-ink/90">
                        {cell || "—"}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="flex justify-end gap-2">
            <button
              onClick={handleCommit}
              disabled={busy}
              className="h-9 px-5 rounded bg-forest-700 hover:bg-forest-800 disabled:opacity-60 text-white text-sm font-medium"
            >
              {busy ? "Processing in background..." : "Queue Async Import"}
            </button>
          </div>
        </div>
      )}

      {/* Import History */}
      <div className="bg-surface border border-line rounded-lg overflow-hidden">
        <div className="px-5 py-3 border-b border-line">
          <h2 className="text-sm font-semibold">Import History</h2>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-canvas text-[11px] uppercase tracking-wider text-muted border-b border-line">
              <tr>
                <th className="text-left px-5 py-2.5 font-medium">File</th>
                <th className="text-left px-3 py-2.5 font-medium">Side</th>
                <th className="text-left px-3 py-2.5 font-medium">Status</th>
                <th className="text-right px-3 py-2.5 font-medium">Imported</th>
                <th className="text-right px-3 py-2.5 font-medium">Duplicates</th>
                <th className="text-right px-3 py-2.5 font-medium">Errors</th>
                <th className="text-left px-5 py-2.5 font-medium">SHA-256</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {batches.length === 0 ? (
                <tr>
                  <td colSpan={7} className="px-5 py-6 text-center text-xs text-muted">
                    No files uploaded yet.
                  </td>
                </tr>
              ) : (
                batches.map((b) => (
                  <tr key={b.id} className="hover:bg-canvas/50">
                    <td className="px-5 py-2.5 text-xs font-medium">{b.filename}</td>
                    <td className="px-3 py-2.5 font-mono text-[11px] text-muted">
                      {b.entry_side === "LEFT_EXPECTED" ? "EXPECTED" : "SETTLED"}
                    </td>
                    <td className="px-3 py-2.5">
                      <StatusBadge value={b.status} />
                    </td>
                    <td className="px-3 py-2.5 text-right num text-xs text-emerald-800">
                      {b.row_count_imported}
                    </td>
                    <td className="px-3 py-2.5 text-right num text-xs text-muted">
                      {b.row_count_duplicate}
                    </td>
                    <td className="px-3 py-2.5 text-right num text-xs text-red-700">
                      {b.row_count_error}
                    </td>
                    <td className="px-5 py-2.5 num text-[11px] text-muted">
                      {b.file_sha256.slice(0, 12)}…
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
