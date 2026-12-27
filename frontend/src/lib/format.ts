export function formatMoney(value: string | number, currency = "USD"): string {
  const num = typeof value === "string" ? Number(value) : value;
  if (!Number.isFinite(num)) return `${currency} 0.00`;
  try {
    return new Intl.NumberFormat("en-US", {
      style: "currency",
      currency: currency.toUpperCase(),
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }).format(num);
  } catch {
    return `${currency.toUpperCase()} ${num.toFixed(2)}`;
  }
}

export function formatPct(conf: string | number): string {
  const num = typeof conf === "string" ? Number(conf) : conf;
  if (!Number.isFinite(num)) return "0%";
  return `${Math.round(num * 100)}%`;
}

export function formatShortDate(iso: string): string {
  return iso.slice(0, 10);
}

export function formatDateTime(iso: string): string {
  return iso.replace("T", " ").slice(0, 19) + " UTC";
}

export function passLabel(passType: string): string {
  const map: Record<string, string> = {
    EXACT: "Exact Match",
    NET_OF_FEE: "Net of Fee",
    FX_CONVERTED: "FX Converted",
    BATCH_MANY_TO_ONE: "Batch / Split",
    FUZZY: "Fuzzy Review",
    MANUAL: "Manual",
  };
  return map[passType] || passType;
}
