import type {
  AuditEvent,
  DashboardSummary,
  EntrySide,
  ExtractionStatus,
  ImportBatch,
  InvoiceExtractionRecord,
  PaginatedLedger,
  ReconMatch,
  ReconRun,
  SourceAccount,
  SpreadsheetPreview,
  UserProfile,
} from "./types";

const API_BASE = import.meta.env.VITE_API_BASE_URL || "/api/v1";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    credentials: "include",
    ...init,
    headers: {
      ...(init.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
      ...(init.headers || {}),
    },
  });
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const data = await res.json();
      detail = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail || data);
    } catch {
      // ignore non-JSON errors
    }
    throw new ApiError(res.status, detail);
  }
  return res.json() as Promise<T>;
}

export const api = {
  // Auth
  me: () => request<UserProfile>("/auth/me"),
  login: (email: string, password: string) =>
    request<{ user: UserProfile }>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),
  register: (payload: {
    organization_name: string;
    base_currency: string;
    full_name: string;
    email: string;
    password: string;
  }) =>
    request<{ user: UserProfile }>("/auth/register", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  demoLogin: () => request<{ user: UserProfile }>("/auth/demo-login", { method: "POST" }),
  logout: () => request<{ status: string }>("/auth/logout", { method: "POST" }),

  // Dashboard & Ledger
  dashboard: () => request<DashboardSummary>("/ledger/dashboard"),
  ledger: (params: URLSearchParams) => request<PaginatedLedger>(`/ledger?${params.toString()}`),
  accounts: () => request<SourceAccount[]>("/accounts"),

  // Imports
  listImports: () => request<ImportBatch[]>("/imports"),
  getImport: (id: string) => request<ImportBatch>(`/imports/${id}`),
  previewImport: (file: File, sheetName?: string) => {
    const fd = new FormData();
    fd.append("file", file);
    if (sheetName) fd.append("sheet_name", sheetName);
    return request<SpreadsheetPreview>("/imports/preview", { method: "POST", body: fd });
  },
  submitImport: (params: {
    file: File;
    entrySide: EntrySide;
    mapping: Record<string, string>;
    sourceAccountId?: string;
    headerRowIndex: number;
    sheetName?: string | null;
    dayFirst: boolean;
  }) => {
    const fd = new FormData();
    fd.append("file", params.file);
    fd.append("entry_side", params.entrySide);
    fd.append("column_mapping_json", JSON.stringify(params.mapping));
    if (params.sourceAccountId) fd.append("source_account_id", params.sourceAccountId);
    fd.append("header_row_index", String(params.headerRowIndex));
    if (params.sheetName) fd.append("sheet_name", params.sheetName);
    fd.append("day_first", String(params.dayFirst));
    return request<ImportBatch>("/imports", { method: "POST", body: fd });
  },

  // Reconciliation
  triggerRun: (payload: Record<string, unknown> = {}) =>
    request<ReconRun>("/reconciliation/runs", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  listRuns: () => request<ReconRun[]>("/reconciliation/runs"),
  getRun: (id: string) => request<ReconRun>(`/reconciliation/runs/${id}`),
  listMatches: (status?: string, passType?: string) => {
    const p = new URLSearchParams();
    if (status) p.set("status", status);
    if (passType) p.set("pass_type", passType);
    const qs = p.toString();
    return request<ReconMatch[]>(`/reconciliation/matches${qs ? `?${qs}` : ""}`);
  },
  reviewMatch: (
    matchId: string,
    payload: { action: "APPROVE" | "REJECT" | "WRITE_OFF"; reason_code?: string; note?: string }
  ) =>
    request<ReconMatch>(`/reconciliation/matches/${matchId}/review`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  auditLog: () => request<AuditEvent[]>("/reconciliation/audit"),

  // Optional Gemini PDF extraction
  extractionStatus: () => request<ExtractionStatus>("/extractions/status"),
  listExtractions: () => request<InvoiceExtractionRecord[]>("/extractions"),
  extractInvoice: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return request<InvoiceExtractionRecord>("/extractions/extract", { method: "POST", body: fd });
  },
  postExtraction: (id: string, payload: Record<string, string>) =>
    request<{ status: string; ledger_entry_id: string }>(`/extractions/${id}/post`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  // Direct download URLs
  closePackUrl: `${API_BASE}/exports/close-pack.xlsx`,
  ledgerCsvUrl: `${API_BASE}/exports/ledger.csv`,
  sampleUrl: (name: "invoices.csv" | "bank.csv") => `${API_BASE}/imports/samples/${name}`,
};
