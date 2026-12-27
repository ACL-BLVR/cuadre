import { useEffect, useState } from "react";
import { Download, Play, RefreshCw } from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { StatusBadge } from "../components/StatusBadge";
import { api } from "../lib/api";
import { formatMoney, passLabel } from "../lib/format";
import type { DashboardSummary, ReconRun } from "../lib/types";

export function DashboardView({
  onGoToQueue,
}: {
  onGoToQueue: () => void;
}) {
  const [summary, setSummary] = useState<DashboardSummary | null>(null);
  const [runs, setRuns] = useState<ReconRun[]>([]);
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function refresh() {
    try {
      const [s, r] = await Promise.all([api.dashboard(), api.listRuns()]);
      setSummary(s);
      setRuns(r);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load dashboard.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    refresh();
  }, []);

  async function handleRunRecon() {
    setRunning(true);
    setError(null);
    try {
      const run = await api.triggerRun({});
      // Poll briefly for background ARQ worker completion
      let latest = run;
      for (let i = 0; i < 15; i++) {
        if (latest.status === "COMPLETED" || latest.status === "FAILED") break;
        await new Promise((r) => setTimeout(r, 700));
        latest = await api.getRun(run.id);
      }
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to trigger reconciliation run.");
    } finally {
      setRunning(false);
    }
  }

  if (loading && !summary) {
    return <div className="p-8 text-sm text-muted">Loading workspace summary...</div>;
  }

  const curr = summary?.base_currency || "USD";
  const passEntries = Object.entries(summary?.by_pass || {}).sort((a, b) => b[1] - a[1]);
  const maxPassCount = Math.max(1, ...passEntries.map(([, c]) => c));

  return (
    <div className="space-y-6">
      {/* Header row */}
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4 border-b border-line pb-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Reconciliation Overview</h1>
          <p className="text-sm text-muted mt-0.5">
            Live position across expected invoices, processor settlements, and bank deposits.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <a
            href={api.closePackUrl}
            className="h-9 px-3.5 rounded border border-line bg-surface hover:border-ink text-sm font-medium inline-flex items-center gap-1.5 transition-colors"
          >
            <Download className="w-3.5 h-3.5" />
            <span>Close Pack (.xlsx)</span>
          </a>
          <button
            onClick={handleRunRecon}
            disabled={running}
            className="h-9 px-4 rounded bg-forest-700 hover:bg-forest-800 disabled:opacity-60 text-white text-sm font-medium inline-flex items-center gap-1.5 transition-colors"
          >
            {running ? <RefreshCw className="w-3.5 h-3.5 animate-spin" /> : <Play className="w-3.5 h-3.5" />}
            <span>{running ? "Running..." : "Run Reconciliation"}</span>
          </button>
        </div>
      </div>

      {error && (
        <div className="p-3 rounded border border-red-200 bg-red-50 text-xs text-red-800">
          {error}
        </div>
      )}

      {/* Compact KPI strip */}
      <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
        <KpiCard
          label="Match Rate"
          value={`${summary?.match_rate_pct.toFixed(1) ?? "0.0"}%`}
          sub={`${summary?.matched_entries ?? 0} of ${summary?.total_entries ?? 0} entries`}
          accent
        />
        <KpiCard
          label="Expected (Left)"
          value={formatMoney(summary?.total_expected_amount ?? "0", curr)}
          sub={`${summary?.left_count ?? 0} invoices / expected`}
        />
        <KpiCard
          label="Settled (Right)"
          value={formatMoney(summary?.total_settled_amount ?? "0", curr)}
          sub={`${summary?.right_count ?? 0} deposits / payouts`}
        />
        <KpiCard
          label="Unmatched Variance"
          value={formatMoney(summary?.open_variance_amount ?? "0", curr)}
          sub={`${summary?.unmatched_left_count ?? 0} AR · ${summary?.unmatched_right_count ?? 0} orphan`}
        />
        <button
          type="button"
          onClick={onGoToQueue}
          className="text-left bg-surface border border-line hover:border-forest-700 rounded-lg p-4 transition-colors"
        >
          <p className="text-[11px] font-medium uppercase tracking-wider text-muted">Entries in Review</p>
          <p className="num text-xl xl:text-2xl font-semibold text-amber-800 mt-1">
            {(summary?.suggested_count ?? 0) + (summary?.exception_count ?? 0)}
          </p>
          <p className="text-xs text-forest-700 mt-1">Open queue →</p>
        </button>
      </div>

      {/* Main grid: cashflow chart + pass breakdown */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <div className="lg:col-span-8 bg-surface border border-line rounded-lg p-5">
          <div className="flex items-center justify-between mb-4">
            <div>
              <h2 className="text-sm font-semibold">Expected vs. Settled Cashflow</h2>
              <p className="text-xs text-muted">Daily nominal volume grouped by transaction date</p>
            </div>
            <div className="flex items-center gap-4 text-xs text-muted">
              <span className="inline-flex items-center gap-1.5">
                <span className="w-2.5 h-2.5 rounded-sm bg-[#1E293B]" /> Expected
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span className="w-2.5 h-2.5 rounded-sm bg-[#14532D]" /> Settled
              </span>
            </div>
          </div>
          <div className="h-64 w-full">
            {summary && summary.cashflow_series.length > 0 ? (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={summary.cashflow_series} margin={{ top: 4, right: 8, left: 0, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="2 3" stroke="#E2E5E9" vertical={false} />
                  <XAxis
                    dataKey="date"
                    tickFormatter={(d) => String(d).slice(5)}
                    tick={{ fontSize: 11, fill: "#5B6472" }}
                    axisLine={{ stroke: "#E2E5E9" }}
                    tickLine={false}
                  />
                  <YAxis
                    tick={{ fontSize: 11, fill: "#5B6472" }}
                    axisLine={false}
                    tickLine={false}
                    width={54}
                    tickFormatter={(v) => `$${v >= 1000 ? `${(v / 1000).toFixed(0)}k` : v}`}
                  />
                  <Tooltip
                    contentStyle={{
                      background: "#FFFFFF",
                      border: "1px solid #E2E5E9",
                      borderRadius: "6px",
                      fontSize: "12px",
                    }}
                  />
                  <Bar dataKey="expected" fill="#1E293B" radius={[2, 2, 0, 0]} maxBarSize={20} />
                  <Bar dataKey="settled" fill="#14532D" radius={[2, 2, 0, 0]} maxBarSize={20} />
                </BarChart>
              </ResponsiveContainer>
            ) : (
              <div className="h-full flex items-center justify-center text-sm text-muted">
                Import statements to visualize expected vs. settled cashflow.
              </div>
            )}
          </div>
        </div>

        <div className="lg:col-span-4 bg-surface border border-line rounded-lg p-5 space-y-4">
          <div>
            <h2 className="text-sm font-semibold">Matches by Engine Pass</h2>
            <p className="text-xs text-muted">Higher-precision deterministic passes run first</p>
          </div>
          {passEntries.length === 0 ? (
            <p className="text-xs text-muted py-6">No reconciliation matches recorded yet.</p>
          ) : (
            <div className="space-y-3">
              {passEntries.map(([passKey, count]) => (
                <div key={passKey} className="space-y-1">
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-medium text-ink">{passLabel(passKey)}</span>
                    <span className="num text-muted">{count}</span>
                  </div>
                  <div className="h-2 bg-canvas rounded overflow-hidden">
                    <div
                      className="h-full bg-forest-700 rounded"
                      style={{ width: `${Math.max(6, (count / maxPassCount) * 100)}%` }}
                    />
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Recent Runs table */}
      <div className="bg-surface border border-line rounded-lg overflow-hidden">
        <div className="px-5 py-3 border-b border-line flex items-center justify-between">
          <h2 className="text-sm font-semibold">Recent Reconciliation Runs</h2>
          <button
            onClick={refresh}
            className="text-xs text-muted hover:text-ink inline-flex items-center gap-1"
          >
            <RefreshCw className="w-3 h-3" /> Refresh
          </button>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-canvas text-[11px] uppercase tracking-wider text-muted border-b border-line">
              <tr>
                <th className="text-left px-5 py-2.5 font-medium">Run ID</th>
                <th className="text-left px-4 py-2.5 font-medium">Status</th>
                <th className="text-right px-4 py-2.5 font-medium">Matched</th>
                <th className="text-right px-4 py-2.5 font-medium">Queued Review</th>
                <th className="text-right px-4 py-2.5 font-medium">Duration</th>
                <th className="text-left px-5 py-2.5 font-medium">Created</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {runs.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-5 py-6 text-center text-xs text-muted">
                    No runs yet. Click "Run Reconciliation" to start your first batch.
                  </td>
                </tr>
              ) : (
                runs.slice(0, 6).map((r) => (
                  <tr key={r.id} className="hover:bg-canvas/50">
                    <td className="px-5 py-2.5 num text-xs text-ink">{r.id.slice(0, 8)}</td>
                    <td className="px-4 py-2.5">
                      <StatusBadge value={r.status} />
                    </td>
                    <td className="px-4 py-2.5 text-right num text-xs">
                      {String(r.summary?.matched_count ?? "—")}
                    </td>
                    <td className="px-4 py-2.5 text-right num text-xs">
                      {String(r.summary?.queued_for_review ?? "—")}
                    </td>
                    <td className="px-4 py-2.5 text-right num text-xs text-muted">
                      {r.summary?.duration_ms ? `${r.summary.duration_ms} ms` : "—"}
                    </td>
                    <td className="px-5 py-2.5 num text-xs text-muted">
                      {r.created_at.replace("T", " ").slice(0, 19)}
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

function KpiCard({
  label,
  value,
  sub,
  accent,
}: {
  label: string;
  value: string;
  sub: string;
  accent?: boolean;
}) {
  return (
    <div className="bg-surface border border-line rounded-lg p-4">
      <p className="text-[11px] font-medium uppercase tracking-wider text-muted">{label}</p>
      <p className={`num text-xl xl:text-2xl font-semibold mt-1 ${accent ? "text-forest-700" : "text-ink"}`}>
        {value}
      </p>
      <p className="text-xs text-muted mt-1">{sub}</p>
    </div>
  );
}
