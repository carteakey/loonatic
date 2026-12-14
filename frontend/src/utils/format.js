export function formatCurrency(amount, currency = 'CAD') {
  const safeAmount = Number.isFinite(Number(amount)) ? Number(amount) : 0;
  try {
    return new Intl.NumberFormat('en-CA', {
      style: 'currency',
      currency: currency || 'CAD',
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }).format(safeAmount);
  } catch {
    return `${safeAmount.toFixed(2)} ${currency || 'CAD'}`;
  }
}

export function formatMoney(amount, currency = 'CAD', hidden = false) {
  return hidden ? '••••••' : formatCurrency(amount, currency);
}

export function formatDelta(pct) {
  const sign = pct >= 0 ? '▲' : '▼';
  return `${sign} ${Math.abs(pct).toFixed(1)}%`;
}

export function formatDate(dateStr) {
  if (!dateStr) return '—';
  const d = new Date(dateStr + 'T00:00:00');
  return d.toLocaleDateString('en-CA', { month: 'short', day: 'numeric' });
}

export function formatDateFull(dateStr) {
  if (!dateStr) return '—';
  const d = new Date(dateStr + 'T00:00:00');
  return d.toLocaleDateString('en-CA', { year: 'numeric', month: 'short', day: 'numeric' });
}

export function formatDateCompact(dateStr) {
  if (!dateStr) return '—';
  return String(dateStr).slice(0, 10);
}

export function formatQuantity(qty) {
  const n = Number(qty);
  if (!Number.isFinite(n)) return '—';
  if (Math.abs(n - Math.round(n)) < 1e-6) return Math.round(n).toLocaleString('en-CA');
  return n.toLocaleString('en-CA', { minimumFractionDigits: 2, maximumFractionDigits: 4 });
}

const ACCOUNT_TYPE_META = {
  chequing: { short: 'CHQ', label: 'Chequing' },
  savings: { short: 'SAV', label: 'Savings' },
  credit_card: { short: 'CC', label: 'Credit Card' },
  tfsa: { short: 'TFSA', label: 'TFSA' },
  rrsp: { short: 'RRSP', label: 'RRSP' },
  fhsa: { short: 'FHSA', label: 'FHSA' },
  margin: { short: 'NREG', label: 'Non-Reg' },
  crypto: { short: 'CRYP', label: 'Crypto' },
  other: { short: 'OTH', label: 'Other' },
};

export function formatAccountType(type) {
  const key = String(type || 'other').toLowerCase();
  return ACCOUNT_TYPE_META[key] || ACCOUNT_TYPE_META.other;
}

/**
 * Split verbose names like "Non-Registered — Self-Directed (HQ4J5Y704CAD)"
 * into a clean display name plus optional short account identifier.
 */
export function parseAccountLabel(name) {
  if (!name) return { label: 'Unassigned', code: '' };
  const match = /^(.*?)\s*\(([A-Z0-9_-]{5,})\)\s*$/.exec(name.trim());
  if (!match) return { label: name.trim(), code: '' };
  const rawCode = match[2];
  const shortCode = rawCode.length > 9 && /(CAD|USD)$/.test(rawCode) ? rawCode.slice(0, -3) : rawCode;
  return { label: match[1].trim() || name.trim(), code: shortCode };
}

const SOURCE_META = {
  wealthsimple: { short: 'WS', label: 'Wealthsimple' },
  simplefin: { short: 'SF', label: 'SimpleFIN' },
  manual: { short: 'MAN', label: 'Manual' },
  csv_td: { short: 'TD', label: 'TD CSV' },
  csv_rbc: { short: 'RBC', label: 'RBC CSV' },
  csv_scotiabank: { short: 'BNS', label: 'Scotiabank CSV' },
  csv_bmo: { short: 'BMO', label: 'BMO CSV' },
  csv_cibc: { short: 'CIBC', label: 'CIBC CSV' },
  csv_generic: { short: 'CSV', label: 'CSV Import' },
};

export function formatSource(source) {
  const key = String(source || '').toLowerCase();
  if (SOURCE_META[key]) return SOURCE_META[key];
  if (!key) return { short: '—', label: 'Unknown' };
  const cleaned = key.replace(/^csv_/, '').replace(/_/g, ' ');
  return { short: cleaned.slice(0, 4).toUpperCase(), label: cleaned.toUpperCase() };
}

const REASON_META = {
  rule: { short: 'RULE', label: 'Matched custom categorization rule' },
  default_rule: { short: 'AUTO', label: 'Matched built-in merchant rule' },
  provider_category: { short: 'PROV', label: 'Categorized by bank/institution' },
  manual: { short: 'EDIT', label: 'Manually categorized' },
  ai: { short: 'AI', label: 'Categorized by AI' },
  transfer: { short: 'XFER', label: 'Detected internal transfer' },
  default: { short: 'DEF', label: 'Default fallback category' },
  unknown: { short: '—', label: 'Unspecified categorization source' },
};

export function formatCategoryReason(reason) {
  const key = String(reason || 'unknown').toLowerCase();
  return REASON_META[key] || { short: key.slice(0, 4).toUpperCase(), label: key };
}

export function cn(...args) {
  return args.filter(Boolean).join(' ');
}
