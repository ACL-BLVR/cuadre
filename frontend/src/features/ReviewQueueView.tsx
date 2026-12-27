import { useCallback, useEffect, useState } from "react";
import { Check, FileWarning, X } from "lucide-react";
import { StatusBadge } from "../components/StatusBadge";
import { api } from "../lib/api";
import { formatMoney, formatPct, passLabel } from "../lib/format";
import type { ReconMatch } from "../lib/types";

export function ReviewQueueView() {
  const [statusTab, setStatusTab] = useState<"PROPOSED" | "CONFIRMED" | "REJECTED" | "ALL">("PROPOSED");
  const [matches, setMatches] = useState<ReconMatch[]>([]);
  const [selectedIdx, setSelectedIdx] = useState(0);
  const [reasonCode, setReasonCode] = useState("BANK_FEE");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    const rows = await api.listMatches(statusTab === "ALL" ? undefined : statusTab);
    setMatches(rows);
    setSelectedIdx(0);
  }, [statusTab]);

  useEffect(() => {
    load();
  }, [load]);

  const active = matches[selectedIdx] || null;

  const act = useCallback(
    async (action: "APPROVE" | "REJECT" | "WRITE_OFF") => {
      if (!active || busy) return;
      setBusy(true);
      try {
        await api.reviewMatch(active.id, {
          action,
          reason_code: action === "WRITE_OFF" ? reasonCode : undefined,
          note: note.trim() || undefined,
        });
        setNote("");
        await load();
      } finally {
        setBusy(false);
      }
    },
    [active, busy, reasonCode, note, load]
  );

  // Keyboard shortcuts: j/k navigate, a approve, r reject
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (["INPUT", "TEXTAREA", "SELECT"].includes((e.target as HTMLElement)?.tagName)) return;
      if (e.key === "j") setSelectedIdx((i) => Math.min(Math.max(0, matches.length - 1), i + 1));
      if (e.key === "k") setSelectedIdx((i) => Math.max(0, i - 1));
      if (e.key === "a" && active?.status === "PROPOSED") act("APPROVE");
      if (e.key === "r" && active?.status === "PROPOSED") act("REJECT");
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [matches.length, active, act]);

  const leftLinks = active?.links.filter((l) => l.entry_side === "LEFT_EXPECTED") || [];
  const rightLinks = active?.links.filter((l) => l.entry_side === "RIGHT_SETTLED") || [];

  return (
    <div className="space-y-5">
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4 border-b border-line pb-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Match Review Queue</h1>
          <p className="text-sm text-muted mt-0.5">
            Inspect lower-confidence FX, batch, and fuzzy candidates. Shortcuts:{" "}
            <kbd className="px-1.5 py-0.5 bg-surface border border-line rounded text-[11px] font-mono">j</kbd>/
            <kbd className="px-1.5 py-0.5 bg-surface border border-line rounded text-[11px] font-mono">k</kbd>{" "}
            move,{" "}
            <kbd className="px-1.5 py-0.5 bg-surface border border-line rounded text-[11px] font-mono">a</kbd>{" "}
            approve,{" "}
            <kbd className="px-1.5 py-0.5 bg-surface border border-line rounded text-[11px] font-mono">r</kbd>{" "}
            reject.
          </p>
        </div>

        <div className="inline-flex border border-line rounded bg-surface p-0.5 text-xs">
          {(["PROPOSED", "CONFIRMED", "REJECTED", "ALL"] as const).map((tab) => (
            <button
              key={tab}
              onClick={() => setStatusTab(tab)}
              className={`px-3 py-1.5 rounded font-medium transition-colors ${
                statusTab === tab ? "bg-ink text-white" : "text-muted hover:text-ink"
              }`}
            >
              {tab === "PROPOSED" ? "Needs Review" : tab[0] + tab.slice(1).toLowerCase()}
            </button>
          ))}
        </div>
      </div>

      {matches.length === 0 ? (
        <div className="bg-surface border border-line rounded-lg p-12 text-center text-sm text-muted">
          No matches in this queue.
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
          {/* Left list */}
          <div className="lg:col-span-4 bg-surface border border-line rounded-lg divide-y divide-line overflow-hidden max-h-[600px] overflow-y-auto">
            {matches.map((m, idx) => (
              <button
                key={m.id}
                type="button"
                onClick={() => setSelectedIdx(idx)}
                className={`w-full text-left p-3.5 transition-colors ${
                  idx === selectedIdx ? "bg-forest-50 border-l-2 border-l-forest-700" : "hover:bg-canvas/60"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-semibold text-ink">{passLabel(m.pass_type)}</span>
                  <span className="num text-xs font-medium text-forest-700">
                    {formatPct(m.confidence)}
                  </span>
                </div>
                <p className="text-xs text-muted line-clamp-2 mt-1">{m.explanation}</p>
                <div className="flex items-center justify-between mt-2">
                  <StatusBadge value={m.status} />
                  <span className="num text-[11px] text-muted">
                    var {formatMoney(m.variance_amount, m.variance_currency)}
                  </span>
                </div>
              </button>
            ))}
          </div>

          {/* Right split comparison */}
          {active && (
            <div className="lg:col-span-8 bg-surface border border-line rounded-lg p-5 space-y-5">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-3">
                <div className="space-y-0.5">
                  <div className="flex items-center gap-2">
                    <h2 className="text-base font-semibold">{passLabel(active.pass_type)}</h2>
                    <StatusBadge value={active.status} />
                  </div>
                  <p className="text-xs text-muted">
                    Confidence <strong className="num text-ink">{formatPct(active.confidence)}</strong>{" "}
                    · Variance{" "}
                    <strong className="num text-ink">
                      {formatMoney(active.variance_amount, active.variance_currency)}
                    </strong>
                    {active.fx_rate_used && (
                      <>
                        {" "}
                        · FX rate <strong className="num text-ink">{active.fx_rate_used}</strong>
                      </>
                    )}
                  </p>
                </div>
                <span className="num text-[11px] text-muted">Match {active.id.slice(0, 8)}</span>
              </div>

              <p className="text-sm text-ink bg-canvas/70 border border-line rounded p-3">
                {active.explanation}
              </p>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div className="space-y-2">
                  <p className="text-[11px] uppercase tracking-wider font-semibold text-muted">
                    Expected (Left · {leftLinks.length})
                  </p>
                  {leftLinks.map((lk) => (
                    <div key={lk.ledger_entry_id} className="border border-line rounded p-3 space-y-1">
                      <div className="flex items-center justify-between">
                        <span className="num text-xs font-semibold">{lk.external_ref || "No Ref"}</span>
                        <span className="num text-xs font-semibold">
                          {formatMoney(lk.amount, lk.currency)}
                        </span>
                      </div>
                      <p className="text-xs text-ink">{lk.counterparty || "—"}</p>
                      <p className="num text-[11px] text-muted">{lk.txn_date}</p>
                    </div>
                  ))}
                </div>

                <div className="space-y-2">
                  <p className="text-[11px] uppercase tracking-wider font-semibold text-forest-700">
                    Settled (Right · {rightLinks.length})
                  </p>
                  {rightLinks.map((lk) => (
                    <div
                      key={lk.ledger_entry_id}
                      className="border border-forest-100 bg-forest-50/30 rounded p-3 space-y-1"
                    >
                      <div className="flex items-center justify-between">
                        <span className="num text-xs font-semibold">{lk.external_ref || "No Ref"}</span>
                        <span className="num text-xs font-semibold">
                          {formatMoney(lk.amount, lk.currency)}
                        </span>
                      </div>
                      <p className="text-xs text-ink">{lk.counterparty || "—"}</p>
                      <p className="num text-[11px] text-muted">{lk.txn_date}</p>
                    </div>
                  ))}
                </div>
              </div>

              {active.status === "PROPOSED" && (
                <div className="border-t border-line pt-4 space-y-3">
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                    <select
                      value={reasonCode}
                      onChange={(e) => setReasonCode(e.target.value)}
                      className="h-9 px-2.5 text-xs rounded border border-line bg-surface box-border"
                    >
                      <option value="BANK_FEE">Write-off: Bank / Wire Fee</option>
                      <option value="FX_ROUNDING">Write-off: FX Spread Rounding</option>
                      <option value="MINOR_DISCOUNT">Write-off: Minor Short-Pay</option>
                      <option value="TIMING_DIFF">Write-off: Timing Adjustment</option>
                    </select>
                    <input
                      value={note}
                      onChange={(e) => setNote(e.target.value)}
                      placeholder="Optional reviewer note (saved to audit log)"
                      className="sm:col-span-2 h-9 px-3 text-xs rounded border border-line bg-canvas/40 box-border"
                    />
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      disabled={busy}
                      onClick={() => act("APPROVE")}
                      className="h-9 px-4 rounded bg-forest-700 hover:bg-forest-800 text-white text-xs font-medium inline-flex items-center gap-1.5"
                    >
                      <Check className="w-3.5 h-3.5" /> Approve Match (a)
                    </button>
                    <button
                      disabled={busy}
                      onClick={() => act("WRITE_OFF")}
                      className="h-9 px-4 rounded border border-line bg-surface hover:border-ink text-xs font-medium inline-flex items-center gap-1.5"
                    >
                      <FileWarning className="w-3.5 h-3.5" /> Write Off Variance
                    </button>
                    <button
                      disabled={busy}
                      onClick={() => act("REJECT")}
                      className="h-9 px-4 rounded border border-red-200 bg-red-50 hover:bg-red-100 text-red-800 text-xs font-medium inline-flex items-center gap-1.5"
                    >
                      <X className="w-3.5 h-3.5" /> Reject to Exceptions (r)
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
