import { useEffect, useState } from "react";
import {
  FileSpreadsheet,
  FileUp,
  LayoutDashboard,
  ListChecks,
  LogOut,
  ShieldCheck,
  Table2,
} from "lucide-react";
import { AuthView } from "./features/AuthView";
import { AuditLogView, InvoiceExtractView } from "./features/AuditAndExtractView";
import { DashboardView } from "./features/DashboardView";
import { ImportWizardView } from "./features/ImportWizardView";
import { LedgerView } from "./features/LedgerView";
import { ReviewQueueView } from "./features/ReviewQueueView";
import { api } from "./lib/api";
import type { UserProfile } from "./lib/types";

type NavKey = "dashboard" | "ledger" | "imports" | "review" | "extract" | "audit";

const NAV_ITEMS: Array<{ key: NavKey; label: string; icon: typeof LayoutDashboard }> = [
  { key: "dashboard", label: "Overview", icon: LayoutDashboard },
  { key: "review", label: "Review Queue", icon: ListChecks },
  { key: "ledger", label: "Ledger", icon: Table2 },
  { key: "imports", label: "Imports", icon: FileSpreadsheet },
  { key: "extract", label: "PDF Extractor", icon: FileUp },
  { key: "audit", label: "Audit Log", icon: ShieldCheck },
];

export default function App() {
  const [user, setUser] = useState<UserProfile | null>(null);
  const [checking, setChecking] = useState(true);
  const [active, setActive] = useState<NavKey>("dashboard");

  useEffect(() => {
    api
      .me()
      .then(setUser)
      .catch(() => setUser(null))
      .finally(() => setChecking(false));
  }, []);

  async function handleLogout() {
    await api.logout().catch(() => {});
    setUser(null);
  }

  if (checking) {
    return (
      <div className="min-h-screen bg-canvas flex items-center justify-center text-sm text-muted">
        Loading Cuadre...
      </div>
    );
  }

  if (!user) {
    return <AuthView onAuthenticated={setUser} />;
  }

  return (
    <div className="min-h-screen bg-canvas flex">
      {/* Crisp neutral sidebar */}
      <aside className="w-56 shrink-0 border-r border-line bg-surface flex flex-col justify-between sticky top-0 h-screen">
        <div>
          <div className="h-14 px-4 border-b border-line flex items-center gap-2.5">
            <div className="w-6 h-6 rounded bg-forest-700 text-white flex items-center justify-center font-mono text-[11px] font-semibold">
              C
            </div>
            <div className="min-w-0">
              <p className="text-sm font-semibold leading-none tracking-tight">Cuadre</p>
              <p className="text-[11px] text-muted truncate mt-0.5">{user.org_name}</p>
            </div>
          </div>

          <nav className="p-2.5 space-y-0.5">
            {NAV_ITEMS.map(({ key, label, icon: Icon }) => {
              const isActive = active === key;
              return (
                <button
                  key={key}
                  onClick={() => setActive(key)}
                  className={`w-full h-9 px-3 rounded text-sm flex items-center gap-2.5 transition-colors ${
                    isActive
                      ? "bg-forest-50 text-forest-800 font-medium"
                      : "text-muted hover:text-ink hover:bg-canvas"
                  }`}
                >
                  <Icon className="w-4 h-4 shrink-0" />
                  <span>{label}</span>
                </button>
              );
            })}
          </nav>
        </div>

        <div className="p-3 border-t border-line space-y-2">
          <div className="px-1.5">
            <p className="text-xs font-medium text-ink truncate">{user.full_name}</p>
            <p className="text-[11px] text-muted truncate">
              {user.role} · {user.org_base_currency}
            </p>
          </div>
          <button
            onClick={handleLogout}
            className="w-full h-8 px-2.5 rounded border border-line hover:border-ink text-xs text-muted hover:text-ink flex items-center justify-center gap-1.5 transition-colors"
          >
            <LogOut className="w-3.5 h-3.5" />
            <span>Sign out</span>
          </button>
        </div>
      </aside>

      {/* Main workspace */}
      <main className="flex-1 min-w-0 p-6 lg:p-8 max-w-6xl">
        {active === "dashboard" && <DashboardView onGoToQueue={() => setActive("review")} />}
        {active === "ledger" && <LedgerView />}
        {active === "imports" && <ImportWizardView />}
        {active === "review" && <ReviewQueueView />}
        {active === "extract" && <InvoiceExtractView />}
        {active === "audit" && <AuditLogView />}
      </main>
    </div>
  );
}
