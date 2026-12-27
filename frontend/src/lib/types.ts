export type UserRole = "OWNER" | "ANALYST" | "VIEWER";
export type EntrySide = "LEFT_EXPECTED" | "RIGHT_SETTLED";
export type EntryDirection = "INFLOW" | "OUTFLOW";
export type LedgerStatus =
  | "UNMATCHED"
  | "SUGGESTED"
  | "MATCHED"
  | "EXCEPTION"
  | "RESOLVED"
  | "VOIDED";
export type MatchPassType =
  | "EXACT"
  | "NET_OF_FEE"
  | "FX_CONVERTED"
  | "BATCH_MANY_TO_ONE"
  | "FUZZY"
  | "MANUAL";
export type MatchStatus = "PROPOSED" | "CONFIRMED" | "REJECTED" | "WRITTEN_OFF";

export interface UserProfile {
  id: string;
  org_id: string;
  org_name: string;
  org_base_currency: string;
  is_demo_org: boolean;
  email: string;
  full_name: string;
  role: UserRole;
  ai_extraction_enabled: boolean;
  created_at: string;
}

export interface SourceAccount {
  id: string;
  name: string;
  source_type: "BANK" | "PROCESSOR" | "INVOICE" | "MANUAL";
  currency: string;
  fee_percent: string | null;
  fee_fixed: string | null;
}

export interface LedgerEntry {
  id: string;
  source_account_id: string | null;
  import_batch_id: string | null;
  entry_side: EntrySide;
  direction: EntryDirection;
  external_ref: string | null;
  raw_ref: string | null;
  counterparty: string;
  raw_counterparty: string;
  description: string;
  txn_date: string;
  amount: string;
  fee_reported: string;
  currency: string;
  status: LedgerStatus;
  created_at: string;
}

export interface PaginatedLedger {
  items: LedgerEntry[];
  total: number;
  page: number;
  page_size: number;
}

export interface SpreadsheetPreview {
  filename: string;
  sheet_names: string[];
  selected_sheet: string | null;
  header_row_index: number;
  headers: string[];
  preview_rows: string[][];
  suggested_mapping: Record<string, string>;
  total_rows_estimate: number;
}

export interface ImportBatch {
  id: string;
  filename: string;
  file_sha256: string;
  file_size_bytes: number;
  entry_side: EntrySide;
  status: "PENDING" | "PROCESSING" | "COMPLETED" | "FAILED";
  row_count_total: number;
  row_count_imported: number;
  row_count_duplicate: number;
  row_count_error: number;
  column_mapping: Record<string, string>;
  error_summary: Array<{ row: number; field: string; raw?: string; reason: string }>;
  created_at: string;
  completed_at: string | null;
}

export interface ReconRun {
  id: string;
  status: "PENDING" | "RUNNING" | "COMPLETED" | "FAILED";
  period_start: string | null;
  period_end: string | null;
  config: Record<string, unknown>;
  summary: Record<string, unknown>;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
}

export interface MatchLinkItem {
  ledger_entry_id: string;
  entry_side: EntrySide;
  txn_date: string;
  external_ref: string | null;
  counterparty: string;
  amount: string;
  allocated_amount: string;
  currency: string;
}

export interface ReconMatch {
  id: string;
  run_id: string | null;
  pass_type: MatchPassType;
  status: MatchStatus;
  confidence: string;
  variance_amount: string;
  variance_currency: string;
  fx_rate_used: string | null;
  explanation: string;
  reason_code: string | null;
  reviewed_at: string | null;
  created_at: string;
  links: MatchLinkItem[];
}

export interface AuditEvent {
  id: string;
  actor_email: string;
  entity_type: string;
  entity_id: string;
  action: string;
  before_state: Record<string, unknown> | null;
  after_state: Record<string, unknown> | null;
  note: string | null;
  created_at: string;
}

export interface DashboardSummary {
  total_entries: number;
  left_count: number;
  right_count: number;
  matched_entries: number;
  unmatched_left_count: number;
  unmatched_right_count: number;
  suggested_count: number;
  exception_count: number;
  match_rate_pct: number;
  total_expected_amount: string;
  total_settled_amount: string;
  open_variance_amount: string;
  base_currency: string;
  by_pass: Record<string, number>;
  cashflow_series: Array<{ date: string; expected: number; settled: number }>;
}

export interface ExtractionStatus {
  enabled: boolean;
  model: string | null;
  reason: string | null;
}

export interface InvoiceExtractionRecord {
  id: string;
  filename: string;
  status: string;
  model_used: string;
  extracted: {
    vendor_name: string;
    invoice_number: string;
    invoice_date: string;
    currency: string;
    total_amount: string;
    direction: "INFLOW" | "OUTFLOW";
    notes: string;
    confidence_warnings: string[];
  };
  confidence_notes: string[];
  posted_ledger_entry_id?: string | null;
  created_at: string;
}
