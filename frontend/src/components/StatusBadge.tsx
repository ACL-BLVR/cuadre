const TONES: Record<string, string> = {
  MATCHED: "bg-emerald-50 text-emerald-800 border-emerald-200",
  CONFIRMED: "bg-emerald-50 text-emerald-800 border-emerald-200",
  RESOLVED: "bg-emerald-50 text-emerald-800 border-emerald-200",
  COMPLETED: "bg-emerald-50 text-emerald-800 border-emerald-200",
  WRITTEN_OFF: "bg-slate-100 text-slate-700 border-slate-300",
  SUGGESTED: "bg-amber-50 text-amber-800 border-amber-200",
  PROPOSED: "bg-amber-50 text-amber-800 border-amber-200",
  PENDING: "bg-slate-100 text-slate-700 border-slate-200",
  PROCESSING: "bg-sky-50 text-sky-800 border-sky-200",
  RUNNING: "bg-sky-50 text-sky-800 border-sky-200",
  UNMATCHED: "bg-slate-100 text-slate-700 border-slate-200",
  EXCEPTION: "bg-red-50 text-red-800 border-red-200",
  REJECTED: "bg-red-50 text-red-800 border-red-200",
  FAILED: "bg-red-50 text-red-800 border-red-200",
  VOIDED: "bg-slate-100 text-slate-500 border-slate-200",
};

export function StatusBadge({ value }: { value: string }) {
  const cls = TONES[value] || "bg-slate-100 text-slate-700 border-slate-200";
  return (
    <span
      className={`inline-flex items-center px-2 py-0.5 rounded text-[11px] font-medium border tracking-tight ${cls}`}
    >
      {value.replace(/_/g, " ")}
    </span>
  );
}
