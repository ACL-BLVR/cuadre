import { useState, type FormEvent } from "react";
import { ArrowRight, CheckCircle2 } from "lucide-react";
import { api, ApiError } from "../lib/api";
import type { UserProfile } from "../lib/types";

export function AuthView({ onAuthenticated }: { onAuthenticated: (user: UserProfile) => void }) {
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [orgName, setOrgName] = useState("");
  const [baseCurrency, setBaseCurrency] = useState("USD");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const res =
        mode === "login"
          ? await api.login(email, password)
          : await api.register({
              organization_name: orgName,
              base_currency: baseCurrency,
              full_name: fullName,
              email,
              password,
            });
      onAuthenticated(res.user);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not sign in.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDemo() {
    setError(null);
    setBusy(true);
    try {
      const res = await api.demoLogin();
      onAuthenticated(res.user);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Demo workspace unavailable.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="min-h-screen bg-canvas flex flex-col lg:flex-row">
      {/* Left column: understated editorial summary */}
      <div className="lg:w-[54%] border-b lg:border-b-0 lg:border-r border-line bg-surface p-8 sm:p-14 flex flex-col justify-between">
        <div className="flex items-center gap-2.5">
          <div className="w-7 h-7 rounded bg-forest-700 text-white flex items-center justify-center font-mono text-xs font-semibold">
            C
          </div>
          <span className="font-semibold tracking-tight text-ink">Cuadre</span>
          <span className="text-xs text-muted border-l border-line pl-2.5 ml-0.5">
            Reconciliation Ledger
          </span>
        </div>

        <div className="max-w-lg py-12 space-y-6">
          <h1 className="text-3xl sm:text-4xl font-semibold tracking-tight leading-[1.15] text-ink">
            Tie out invoices, payouts, and bank statements with exact decimal precision.
          </h1>
          <p className="text-[15px] text-muted leading-relaxed">
            A multi-currency reconciliation platform engineered for finance and operations teams:
            PostgreSQL NUMERIC(18,4) storage, SHA-256 import idempotency, async ARQ workers,
            immutable audit logs, and live-formula Excel close packs.
          </p>

          <ul className="space-y-2.5 pt-2 text-sm text-ink">
            {[
              "4-pass engine: Exact, Net-of-Fee, FX (Frankfurter API), Batch/Split & Fuzzy",
              "Messy CSV/XLSX import wizard handling US/EU number formats & header offsets",
              "Keyboard-driven exception review queue with mandatory write-off reason codes",
              "Board-ready 5-tab .xlsx Close Pack with live SUMIFS/COUNTIFS formulas",
            ].map((item) => (
              <li key={item} className="flex items-start gap-2.5">
                <CheckCircle2 className="w-4 h-4 text-forest-700 mt-0.5 shrink-0" />
                <span>{item}</span>
              </li>
            ))}
          </ul>
        </div>

        <p className="text-xs text-muted">
          Built by Alejandro Arcila · FastAPI · PostgreSQL 16 · Redis/ARQ · React/TypeScript
        </p>
      </div>

      {/* Right column: clean auth form + 1-click demo sandbox */}
      <div className="flex-1 p-8 sm:p-14 flex items-center justify-center">
        <div className="w-full max-w-sm space-y-6">
          <div className="bg-surface border border-line rounded-lg p-6 space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-semibold">
                {mode === "login" ? "Sign in to workspace" : "Create workspace"}
              </h2>
              <button
                type="button"
                onClick={() => {
                  setMode(mode === "login" ? "register" : "login");
                  setError(null);
                }}
                className="text-xs font-medium text-forest-700 hover:underline"
              >
                {mode === "login" ? "New workspace" : "Have an account?"}
              </button>
            </div>

            {error && (
              <div className="p-2.5 rounded border border-red-200 bg-red-50 text-xs text-red-800">
                {error}
              </div>
            )}

            <form onSubmit={handleSubmit} className="space-y-3">
              {mode === "register" && (
                <>
                  <div className="space-y-1">
                    <label className="block text-xs font-medium text-muted">Workspace name</label>
                    <input
                      required
                      value={orgName}
                      onChange={(e) => setOrgName(e.target.value)}
                      placeholder="Northstar Commerce"
                      className="w-full h-9 px-3 text-sm rounded border border-line bg-canvas/50 focus:outline-none focus:border-forest-700"
                    />
                  </div>
                  <div className="grid grid-cols-3 gap-2">
                    <div className="col-span-2 space-y-1">
                      <label className="block text-xs font-medium text-muted">Full name</label>
                      <input
                        required
                        value={fullName}
                        onChange={(e) => setFullName(e.target.value)}
                        placeholder="Jane Doe"
                        className="w-full h-9 px-3 text-sm rounded border border-line bg-canvas/50 focus:outline-none focus:border-forest-700"
                      />
                    </div>
                    <div className="space-y-1">
                      <label className="block text-xs font-medium text-muted">Currency</label>
                      <select
                        value={baseCurrency}
                        onChange={(e) => setBaseCurrency(e.target.value)}
                        className="w-full h-9 px-2 text-sm rounded border border-line bg-canvas/50 focus:outline-none focus:border-forest-700"
                      >
                        <option value="USD">USD</option>
                        <option value="EUR">EUR</option>
                        <option value="GBP">GBP</option>
                        <option value="MXN">MXN</option>
                      </select>
                    </div>
                  </div>
                </>
              )}

              <div className="space-y-1">
                <label className="block text-xs font-medium text-muted">Work email</label>
                <input
                  required
                  type="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="analyst@company.com"
                  className="w-full h-9 px-3 text-sm rounded border border-line bg-canvas/50 focus:outline-none focus:border-forest-700"
                />
              </div>

              <div className="space-y-1">
                <label className="block text-xs font-medium text-muted">Password</label>
                <input
                  required
                  type="password"
                  minLength={mode === "register" ? 8 : 1}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="••••••••"
                  className="w-full h-9 px-3 text-sm rounded border border-line bg-canvas/50 focus:outline-none focus:border-forest-700"
                />
              </div>

              <button
                type="submit"
                disabled={busy}
                className="w-full h-9 rounded bg-forest-700 hover:bg-forest-800 disabled:opacity-60 text-white text-sm font-medium transition-colors"
              >
                {busy ? "Working..." : mode === "login" ? "Sign in" : "Create workspace"}
              </button>
            </form>
          </div>

          {/* Isolated Demo Sandbox */}
          <div className="bg-forest-50/70 border border-forest-100 rounded-lg p-5 space-y-2.5">
            <p className="text-xs font-semibold text-forest-800 uppercase tracking-wider">
              Recruiter / Reviewer Sandbox
            </p>
            <p className="text-xs text-muted leading-relaxed">
              Skip registration and inspect a pre-seeded multi-currency workspace (invoices, Stripe
              fees, EUR/GBP FX, batch payouts, split payments, and open exceptions).
            </p>
            <button
              type="button"
              disabled={busy}
              onClick={handleDemo}
              className="w-full h-9 rounded border border-forest-700 text-forest-700 hover:bg-forest-700 hover:text-white text-sm font-medium flex items-center justify-center gap-1.5 transition-colors"
            >
              <span>Explore Demo Workspace</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
