import { useCallback, useEffect, useState } from "react";
import { Download, Search } from "lucide-react";
import { StatusBadge } from "../components/StatusBadge";
import { api } from "../lib/api";
import { formatMoney } from "../lib/format";
import type { PaginatedLedger } from "../lib/types";

export function LedgerView() {
  const [data, setData] = useState<PaginatedLedger | null>(null);
  const [q, setQ] = useState("");
  const [side, setSide] = useState("");
  const [status, setStatus] = useState("");
  const [currency, setCurrency] = useState("");
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const p = new URLSearchParams({ page: String(page), page_size: "30" });
      if (q.trim()) p.set("q", q.trim());
      if (side) p.set("side", side);
      if (status) p.set("status", status);
      if (currency) p.set("currency", currency);
      setData(await api.ledger(p));
    } finally {
      setLoading(false);
    }
  }, [q, side, status, currency, page]);

  useEffect(() => {
    const t = setTimeout(load, 200);
    return () => clearTimeout(t);
  }, [load]);

  const totalPages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1;

  return (
    <div className="space-y-5">
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4 border-b border-line pb-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Ledger Explorer</h1>
          <p className="text-sm text-muted mt-0.5">
            Every normalized invoice, processor settlement, and bank deposit stored in PostgreSQL.
          </p>
        </div>
        <a
          href={api.ledgerCsvUrl}
          className="h-9 px-3.5 rounded border border-line bg-surface hover:border-ink text-sm font-medium inline-flex items-center gap-1.5"
        >
          <Download className="w-3.5 h-3.5" />
          <span>Export CSV</span>
        </a>
      </div>

      {/* Filters */}
      <div className="bg-surface border border-line rounded-lg p-3 flex flex-wrap items-center gap-2.5">
        <div className="relative flex-1 min-w-[220px]">
          <Search className="w-3.5 h-3.5 text-muted absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            value={q}
            onChange={(e) => {
              setQ(e.target.value);
              setPage(1);
            }}
            placeholder="Search reference, counterparty, or memo..."
            className="w-full h-8 pl-8 pr-3 text-sm rounded border border-line bg-canvas/40 focus:outline-none focus:border-forest-700"
          />
        </div>
        <select
          value={side}
          onChange={(e) => {
            setSide(e.target.value);
            setPage(1);
          }}
          className="h-8 px-2.5 text-xs rounded border border-line bg-surface"
        >
          <option value="">All Sides</option>
          <option value="LEFT_EXPECTED">Expected (Left)</option>
          <option value="RIGHT_SETTLED">Settled (Right)</option>
        </select>
        <select
          value={status}
          onChange={(e) => {
            setStatus(e.target.value);
            setPage(1);
          }}
          className="h-8 px-2.5 text-xs rounded border border-line bg-surface"
        >
          <option value="">All Statuses</option>
          <option value="UNMATCHED">Unmatched</option>
          <option value="SUGGESTED">Suggested</option>
          <option value="MATCHED">Matched</option>
          <option value="EXCEPTION">Exception</option>
          <option value="RESOLVED">Resolved</option>
        </select>
        <select
          value={currency}
          onChange={(e) => {
            setCurrency(e.target.value);
            setPage(1);
          }}
          className="h-8 px-2.5 text-xs rounded border border-line bg-surface"
        >
          <option value="">All Currencies</option>
          <option value="USD">USD</option>
          <option value="EUR">EUR</option>
          <option value="GBP">GBP</option>
          <option value="MXN">MXN</option>
          <option value="BRL">BRL</option>
        </select>
      </div>

      {/* Dense table */}
      <div className="bg-surface border border-line rounded-lg overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-canvas text-[11px] uppercase tracking-wider text-muted border-b border-line">
              <tr>
                <th className="text-left px-4 py-2.5 font-medium">Date</th>
                <th className="text-left px-3 py-2.5 font-medium">Side</th>
                <th className="text-left px-3 py-2.5 font-medium">Reference</th>
                <th className="text-left px-3 py-2.5 font-medium">Counterparty</th>
                <th className="text-left px-3 py-2.5 font-medium">Memo</th>
                <th className="text-right px-3 py-2.5 font-medium">Amount</th>
                <th className="text-left px-4 py-2.5 font-medium">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {loading && !data ? (
                <tr>
                  <td colSpan={7} className="px-4 py-8 text-center text-xs text-muted">
                    Loading ledger...
                  </td>
                </tr>
              ) : !data || data.items.length === 0 ? (
                <tr>
                  <td colSpan={7} className="px-4 py-8 text-center text-xs text-muted">
                    No ledger entries match the current filters.
                  </td>
                </tr>
              ) : (
                data.items.map((e) => (
                  <tr key={e.id} className="hover:bg-canvas/50">
                    <td className="px-4 py-2 num text-xs text-muted whitespace-nowrap">
                      {e.txn_date}
                    </td>
                    <td className="px-3 py-2 text-xs whitespace-nowrap">
                      <span
                        className={`font-mono text-[11px] ${
                          e.entry_side === "LEFT_EXPECTED" ? "text-slate-700" : "text-forest-700"
                        }`}
                      >
                        {e.entry_side === "LEFT_EXPECTED" ? "EXPECTED" : "SETTLED"}
                      </span>
                    </td>
                    <td className="px-3 py-2 num text-xs font-medium whitespace-nowrap">
                      {e.external_ref || <span className="text-muted">—</span>}
                    </td>
                    <td className="px-3 py-2 text-xs max-w-[180px] truncate">{e.counterparty || "—"}</td>
                    <td className="px-3 py-2 text-xs text-muted max-w-[220px] truncate">
                      {e.description || "—"}
                    </td>
                    <td className="px-3 py-2 num text-xs text-right font-medium whitespace-nowrap">
                      {formatMoney(e.amount, e.currency)}
                    </td>
                    <td className="px-4 py-2 whitespace-nowrap">
                      <StatusBadge value={e.status} />
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        {/* Pagination */}
        <div className="px-4 py-2.5 border-t border-line bg-canvas/50 flex items-center justify-between text-xs text-muted">
          <span className="num">
            {data ? `${data.total.toLocaleString()} entries · page ${data.page} of ${totalPages}` : ""}
          </span>
          <div className="flex items-center gap-2">
            <button
              disabled={page <= 1}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              className="px-2.5 py-1 rounded border border-line bg-surface disabled:opacity-40"
            >
              Prev
            </button>
            <button
              disabled={page >= totalPages}
              onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
              className="px-2.5 py-1 rounded border border-line bg-surface disabled:opacity-40"
            >
              Next
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
