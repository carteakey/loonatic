import { Fragment, useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowLeftRight,
  ChevronDown,
  ChevronRight,
  Download,
  Edit2,
  Plus,
  Save,
  Search,
  SlidersHorizontal,
  Split,
  Trash2,
  Undo2,
  X,
} from 'lucide-react';
import { useStore } from '../../store/ledger';
import { api } from '../../api/client';
import {
  cn,
  formatAccountType,
  formatCategoryReason,
  formatDateCompact,
  formatMoney,
  formatSource,
  parseAccountLabel,
} from '../../utils/format';
import AccountPicker from '../common/AccountPicker';
import SortTh from '../common/SortTh';

const PERIODS = [
  { key: '30', d: 30, l: '30D' },
  { key: '90', d: 90, l: '90D' },
  { key: '365', d: 365, l: '1Y' },
  { key: 'last_month', l: 'Last Mo' },
  { key: 'all', d: 3650, l: 'All' },
];

const DENSITIES = [
  { key: 'ultra', label: 'Ultra' },
  { key: 'compact', label: 'Compact' },
  { key: 'comfortable', label: 'Comfy' },
];

const PAGE_SIZES = [50, 100, 250];

const SAVED_VIEWS = [
  { key: 'uncategorized', label: 'Uncategorized (Other)', patch: { category: 'Other', flow: '' } },
  { key: 'pending', label: 'Pending only', patch: { flow: 'pending', category: '' } },
  { key: 'transfers', label: 'Transfers only', patch: { flow: 'transfer', category: '' } },
  { key: 'manual', label: 'Manual only', patch: { source: 'manual', flow: '' } },
  { key: 'off_budget', label: 'All + Off-budget', patch: { includeOffBudget: true, accountId: '', flow: '' } },
  { key: 'subscriptions', label: 'Subscriptions', patch: { category: 'Subscriptions', flow: '' } },
];

const emptyForm = {
  date: new Date().toISOString().slice(0, 10),
  merchant: '',
  amount: '',
  account_id: '',
  category: 'Other',
  currency: 'CAD',
  memo: '',
};

function dateInputValue(d) {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
}

function lastMonthRange() {
  const now = new Date();
  const first = new Date(now.getFullYear(), now.getMonth() - 1, 1);
  const last = new Date(now.getFullYear(), now.getMonth(), 0);
  return { start: dateInputValue(first), end: dateInputValue(last) };
}

function readLedgerUrlState() {
  const query = new URLSearchParams(window.location.search);
  const bool = (value) => value === '1' || value === 'true';
  const rawLimit = Number(query.get('limit'));
  return {
    days: Number(query.get('days')) || 30,
    periodKey: query.get('period') || '30',
    search: query.get('search') || '',
    category: query.get('category') || '',
    sourceFilter: query.get('source') || '',
    flow: query.get('flow') || '',
    accountId: query.get('account_id') || '',
    includeOffBudget: bool(query.get('include_off_budget')),
    startDate: query.get('start_date') || '',
    endDate: query.get('end_date') || '',
    amountMin: query.get('amount_min') || '',
    amountMax: query.get('amount_max') || '',
    page: Number(query.get('page')) || 0,
    pageSize: PAGE_SIZES.includes(rawLimit) ? rawLimit : 100,
    sort: { by: query.get('sort_by') || 'date', dir: query.get('sort_dir') || 'desc' },
  };
}

/**
 * Determine whether `description` adds meaningful context beyond `merchant`
 * (e.g. dividend security details, trade info) rather than just echoing "Purchase: <merchant>".
 */
function usefulDescription(tx) {
  const desc = (tx.description || '').trim();
  if (!desc) return '';
  const merchant = (tx.normalized_merchant || tx.merchant || '').trim().toLowerCase();
  const lowered = desc.toLowerCase();
  if (!merchant) return desc;
  if (lowered === merchant) return '';
  if (lowered === `purchase: ${merchant}` || lowered === `payment: ${merchant}`) return '';
  return desc;
}

export default function Transactions() {
  const {
    transactions,
    transactionsTotal,
    transactionsSummary,
    transactionsLoading,
    fetchTransactions,
    selectedAccountId,
    setSelectedAccountId,
    ledgerJumpFilter,
    clearLedgerJumpFilter,
    hideBalances,
    setView,
  } = useStore();

  const initialUrlState = useMemo(() => readLedgerUrlState(), []);
  const [days, setDays] = useState(initialUrlState.days);
  const [periodKey, setPeriodKey] = useState(initialUrlState.periodKey);
  const [searchInput, setSearchInput] = useState(initialUrlState.search);
  const [search, setSearch] = useState(initialUrlState.search);
  const [category, setCategory] = useState(initialUrlState.category);
  const [sourceFilter, setSourceFilter] = useState(initialUrlState.sourceFilter);
  const [flow, setFlow] = useState(initialUrlState.flow);
  const [accountId, setAccountId] = useState(selectedAccountId || initialUrlState.accountId);
  const [includeOffBudget, setIncludeOffBudget] = useState(initialUrlState.includeOffBudget);
  const [startDate, setStartDate] = useState(initialUrlState.startDate);
  const [endDate, setEndDate] = useState(initialUrlState.endDate);
  const [amountMin, setAmountMin] = useState(initialUrlState.amountMin);
  const [amountMax, setAmountMax] = useState(initialUrlState.amountMax);
  const [page, setPage] = useState(initialUrlState.page);
  const [pageSize, setPageSize] = useState(initialUrlState.pageSize);
  const [sort, setSort] = useState(initialUrlState.sort);
  const [selected, setSelected] = useState(new Set());
  const [expandedId, setExpandedId] = useState(null);
  const [categories, setCategories] = useState([]);
  const [accounts, setAccounts] = useState([]);
  const [advancedOpen, setAdvancedOpen] = useState(
    Boolean(
      initialUrlState.startDate
      || initialUrlState.endDate
      || initialUrlState.amountMin
      || initialUrlState.amountMax
      || initialUrlState.sourceFilter,
    ),
  );
  const [density, setDensity] = useState(() => {
    const saved = localStorage.getItem('loonatic_ledger_density');
    return ['ultra', 'compact', 'comfortable'].includes(saved) ? saved : 'compact';
  });
  const [savedView, setSavedView] = useState('');
  const [showManual, setShowManual] = useState(false);
  const [manualForm, setManualForm] = useState(emptyForm);
  const [editing, setEditing] = useState(null);
  const [splitTarget, setSplitTarget] = useState(null);
  const [undoState, setUndoState] = useState(null);
  const [status, setStatus] = useState(null);
  const [mutating, setMutating] = useState(false);
  const searchRef = useRef(null);

  const manualAccounts = accounts.filter((a) => a.source === 'manual');

  // Debounce merchant/description search and reset to page 0 when query changes
  useEffect(() => {
    const handle = window.setTimeout(() => {
      setSearch((prev) => {
        if (prev !== searchInput) setPage(0);
        return searchInput;
      });
    }, 180);
    return () => window.clearTimeout(handle);
  }, [searchInput]);

  // Sync cross-view jump filters (e.g. clicking a category/merchant on Dashboard or an account on Accounts)
  useEffect(() => {
    if (!ledgerJumpFilter) return;
    if (ledgerJumpFilter.accountId !== undefined) setAccountId(String(ledgerJumpFilter.accountId));
    if (ledgerJumpFilter.category !== undefined) setCategory(ledgerJumpFilter.category);
    if (ledgerJumpFilter.search !== undefined) {
      setSearchInput(ledgerJumpFilter.search);
      setSearch(ledgerJumpFilter.search);
    }
    if (ledgerJumpFilter.days !== undefined) {
      setDays(ledgerJumpFilter.days);
      setPeriodKey(ledgerJumpFilter.periodKey || String(ledgerJumpFilter.days));
      setStartDate('');
      setEndDate('');
    }
    if (ledgerJumpFilter.includeOffBudget !== undefined) setIncludeOffBudget(Boolean(ledgerJumpFilter.includeOffBudget));
    setPage(0);
    clearLedgerJumpFilter();
  }, [ledgerJumpFilter, clearLedgerJumpFilter]);

  // Sync direct selectedAccountId updates from store
  useEffect(() => {
    if (selectedAccountId && String(selectedAccountId) !== String(accountId)) {
      setAccountId(String(selectedAccountId));
      setPage(0);
    }
  }, [selectedAccountId]);

  const params = useMemo(() => ({
    days,
    start_date: startDate || undefined,
    end_date: endDate || undefined,
    amount_min: amountMin || undefined,
    amount_max: amountMax || undefined,
    category: category || undefined,
    source: sourceFilter || undefined,
    flow: flow || undefined,
    account_id: accountId || undefined,
    search: search || undefined,
    include_off_budget: includeOffBudget,
    limit: pageSize,
    offset: page * pageSize,
    sort_by: sort.by,
    sort_dir: sort.dir,
  }), [days, startDate, endDate, amountMin, amountMax, category, sourceFilter, flow, accountId, search, includeOffBudget, page, pageSize, sort]);

  const refresh = () => fetchTransactions(params).catch((e) => showStatus('error', e.message));

  useEffect(() => {
    api.getCategories().then((d) => setCategories(d.categories || [])).catch(() => {});
    api.getAccounts().then((d) => setAccounts(d.accounts || [])).catch(() => {});
  }, []);

  useEffect(() => {
    refresh();
    setSelected(new Set());
  }, [params]);

  useEffect(() => {
    const query = new URLSearchParams();
    Object.entries({
      days,
      period: periodKey,
      search,
      category,
      account_id: accountId,
      source: sourceFilter,
      flow,
      include_off_budget: includeOffBudget ? '1' : '',
      start_date: startDate,
      end_date: endDate,
      amount_min: amountMin,
      amount_max: amountMax,
      page,
      limit: pageSize !== 100 ? pageSize : '',
      sort_by: sort.by,
      sort_dir: sort.dir,
    }).forEach(([key, value]) => {
      if (value !== undefined && value !== null && value !== '' && !(key === 'page' && value === 0)) {
        query.set(key, value);
      }
    });
    const next = `${window.location.pathname}${query.toString() ? `?${query}` : ''}`;
    window.history.replaceState(null, '', next);
  }, [days, periodKey, search, category, sourceFilter, flow, accountId, includeOffBudget, startDate, endDate, amountMin, amountMax, page, pageSize, sort]);

  useEffect(() => {
    const onKeyDown = (event) => {
      if (event.key === '/' && !['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName)) {
        event.preventDefault();
        searchRef.current?.focus();
      }
      if (event.key === 'Escape') {
        if (document.activeElement === searchRef.current) searchRef.current.blur();
        if (selected.size) setSelected(new Set());
        if (expandedId !== null) setExpandedId(null);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [selected, expandedId]);

  const pageCount = Math.max(1, Math.ceil(transactionsTotal / pageSize));
  const rangeStart = transactionsTotal === 0 ? 0 : page * pageSize + 1;
  const rangeEnd = Math.min(transactionsTotal, (page + 1) * pageSize);

  const showStatus = (type, text) => {
    setStatus({ type, text });
    useStore.getState().pushToast({ type, text });
  };

  const validateForm = (form) => {
    if (!form.date) return 'Date is required.';
    if (!form.merchant?.trim()) return 'Merchant is required.';
    if (!form.account_id) return 'Choose a manual account.';
    if (Number.isNaN(parseFloat(form.amount))) return 'Amount must be a number.';
    if (!form.currency?.trim()) return 'Currency is required.';
    return null;
  };

  const handleCategoryChange = async (tx, newCategory) => {
    const previousCategory = tx.category;
    const previousReason = tx.category_reason;
    useStore.setState((s) => ({
      transactions: s.transactions.map((t) => (
        t.id === tx.id ? { ...t, category: newCategory, category_reason: 'manual' } : t
      )),
    }));
    try {
      await api.updateTransaction(tx.id, { category: newCategory, apply_to_merchant: false });
      setUndoState({ id: tx.id, previousCategory, merchant: tx.merchant, newCategory, isSplitChild: Boolean(tx.parent_transaction_id) });
      showStatus('success', `Category updated for this transaction (${tx.merchant}).`);
    } catch (e) {
      useStore.setState((s) => ({
        transactions: s.transactions.map((t) => (
          t.id === tx.id ? { ...t, category: previousCategory, category_reason: previousReason } : t
        )),
      }));
      showStatus('error', `Update failed: ${e.message}`);
    }
  };

  const undoCategoryChange = async () => {
    if (!undoState) return;
    setMutating(true);
    try {
      await api.updateTransaction(undoState.id, { category: undoState.previousCategory, apply_to_merchant: false });
      await refresh();
      showStatus('success', `Restored category for ${undoState.merchant}.`);
      setUndoState(null);
    } catch (e) {
      showStatus('error', `Undo failed: ${e.message}`);
    }
    setMutating(false);
  };

  const applyCategoryToMerchant = async () => {
    if (!undoState) return;
    setMutating(true);
    try {
      await api.updateTransaction(undoState.id, { category: undoState.newCategory, apply_to_merchant: true });
      const { merchant, newCategory } = undoState;
      setUndoState(null);
      showStatus('success', `Merchant rule saved: ${merchant} → ${newCategory}.`);
    } catch (e) {
      showStatus('error', `Merchant rule failed: ${e.message}`);
    }
    setMutating(false);
  };

  const createManual = async () => {
    const error = validateForm(manualForm);
    if (error) {
      showStatus('error', error);
      return;
    }
    setMutating(true);
    setStatus(null);
    try {
      await api.createTransaction({
        ...manualForm,
        amount: parseFloat(manualForm.amount),
        account_id: parseInt(manualForm.account_id, 10),
      });
      setManualForm(emptyForm);
      setShowManual(false);
      await refresh();
      showStatus('success', 'Manual transaction created.');
    } catch (e) {
      showStatus('error', e.message);
    }
    setMutating(false);
  };

  const saveEdit = async () => {
    const error = validateForm(editing);
    if (error) {
      showStatus('error', error);
      return;
    }
    setMutating(true);
    setStatus(null);
    try {
      await api.updateTransaction(editing.id, {
        date: editing.date,
        merchant: editing.merchant,
        amount: parseFloat(editing.amount),
        account_id: parseInt(editing.account_id, 10),
        category: editing.category,
        currency: editing.currency,
        memo: editing.memo || null,
      });
      setEditing(null);
      await refresh();
      showStatus('success', 'Manual transaction saved.');
    } catch (e) {
      showStatus('error', e.message);
    }
    setMutating(false);
  };

  const deleteManual = async (tx) => {
    if (!window.confirm(`Delete manual transaction "${tx.merchant}"? This cannot be undone.`)) return;
    setMutating(true);
    setStatus(null);
    try {
      await api.deleteTransaction(tx.id);
      await refresh();
      showStatus('success', 'Manual transaction deleted.');
    } catch (e) {
      showStatus('error', e.message);
    }
    setMutating(false);
  };

  const handleUnsplit = async (tx) => {
    const parentId = tx.parent_transaction_id;
    if (!parentId) return;
    if (!window.confirm(`Unsplit "${tx.merchant}"? Allocations will be removed and the original transaction restored.`)) return;
    setMutating(true);
    setStatus(null);
    try {
      await api.unsplitTransaction(parentId);
      await refresh();
      showStatus('success', 'Transaction unsplit.');
    } catch (e) {
      showStatus('error', e.message);
    }
    setMutating(false);
  };

  const bulkCategory = async (newCategory) => {
    const count = selected.size;
    setMutating(true);
    setStatus(null);
    try {
      await api.bulkTransactions({ ids: [...selected], category: newCategory });
      setSelected(new Set());
      await refresh();
      showStatus('success', `${count} transactions updated.`);
    } catch (e) {
      showStatus('error', e.message);
    }
    setMutating(false);
  };

  const bulkMark = async (kind) => {
    const count = selected.size;
    setMutating(true);
    setStatus(null);
    try {
      await api.bulkTransactions({ ids: [...selected], [kind === 'transfer' ? 'mark_transfer' : 'mark_other']: true });
      setSelected(new Set());
      await refresh();
      showStatus('success', `${count} transactions marked ${kind === 'transfer' ? 'Transfer' : 'Other'}.`);
    } catch (e) {
      showStatus('error', e.message);
    }
    setMutating(false);
  };

  const bulkDelete = async () => {
    if (!window.confirm(`Delete ${selected.size} selected manual transactions? This cannot be undone.`)) return;
    setMutating(true);
    setStatus(null);
    try {
      await api.bulkTransactions({ ids: [...selected], delete: true });
      setSelected(new Set());
      await refresh();
      showStatus('success', 'Selected manual transactions deleted.');
    } catch (e) {
      showStatus('error', e.message);
    }
    setMutating(false);
  };

  const downloadCsv = async () => {
    const token = localStorage.getItem('loonatic_token')
      || localStorage.getItem('autofin_token')
      || localStorage.getItem('clawfin_token');
    const res = await fetch(api.exportTransactionsUrl(params), {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!res.ok) {
      showStatus('error', `Export failed: HTTP ${res.status}`);
      return;
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'loonatic-ledger.csv';
    a.click();
    URL.revokeObjectURL(url);
  };

  const toggleSelected = (id) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const toggleSort = (by) => {
    setSort((current) => {
      const next = current.by === by && current.dir === 'desc'
        ? { by, dir: 'asc' }
        : { by, dir: 'desc' };
      setPage(0);
      return next;
    });
  };

  const setPeriod = (period) => {
    setPeriodKey(period.key);
    setPage(0);
    if (period.key === 'last_month') {
      const { start, end } = lastMonthRange();
      setStartDate(start);
      setEndDate(end);
      setDays(3650);
      return;
    }
    setDays(period.d);
    setStartDate('');
    setEndDate('');
  };

  const clearFilters = () => {
    setDays(30);
    setPeriodKey('30');
    setSearchInput('');
    setSearch('');
    setCategory('');
    setSourceFilter('');
    setFlow('');
    setAccountId('');
    setSelectedAccountId('');
    setIncludeOffBudget(false);
    setStartDate('');
    setEndDate('');
    setAmountMin('');
    setAmountMax('');
    setPage(0);
    setSort({ by: 'date', dir: 'desc' });
    setSelected(new Set());
    setSavedView('');
    setExpandedId(null);
  };

  const applySavedView = (viewKey) => {
    if (!viewKey) {
      clearFilters();
      return;
    }
    const next = SAVED_VIEWS.find((candidate) => candidate.key === viewKey);
    if (!next) return;
    setSavedView(viewKey);
    setPage(0);
    if (next.patch.days !== undefined) setDays(next.patch.days);
    if (next.patch.periodKey !== undefined) setPeriodKey(next.patch.periodKey);
    if (next.patch.category !== undefined) setCategory(next.patch.category);
    if (next.patch.source !== undefined) setSourceFilter(next.patch.source);
    if (next.patch.flow !== undefined) setFlow(next.patch.flow);
    if (next.patch.accountId !== undefined) {
      setAccountId(next.patch.accountId);
      setSelectedAccountId(next.patch.accountId);
    }
    if (next.patch.includeOffBudget !== undefined) setIncludeOffBudget(next.patch.includeOffBudget);
  };

  const handleDensity = (next) => {
    setDensity(next);
    localStorage.setItem('loonatic_ledger_density', next);
  };

  const handleManualClick = () => {
    if (manualAccounts.length === 0) {
      showStatus('error', 'No manual account yet — create one in Accounts first.');
      return;
    }
    setShowManual((prev) => !prev);
  };

  const allVisibleSelected = transactions.length > 0 && transactions.every((t) => selected.has(t.id));

  const activeAdvancedCount = [startDate, endDate, amountMin, amountMax, sourceFilter, savedView].filter(Boolean).length;
  const hasAnyFilter = Boolean(
    accountId || includeOffBudget || search || category || sourceFilter || flow
    || startDate || endDate || amountMin || amountMax || periodKey !== '30',
  );

  // Compute current page debit/credit subtotals & detect mixed currencies
  const pageTotals = useMemo(() => {
    const ccys = new Set();
    let debit = 0;
    let credit = 0;
    for (const tx of transactions) {
      ccys.add((tx.currency || 'CAD').toUpperCase());
      if (tx.debit != null) debit += tx.debit;
      else if (tx.amount < 0) debit += Math.abs(tx.amount);
      if (tx.credit != null) credit += tx.credit;
      else if (tx.amount > 0) credit += tx.amount;
    }
    const ccyList = [...ccys];
    return {
      debit,
      credit,
      currency: ccyList.length === 1 ? ccyList[0] : null,
      mixed: ccyList.length > 1,
    };
  }, [transactions]);

  const summaryCurrencies = useMemo(() => {
    const byCcy = transactionsSummary?.by_currency;
    if (!byCcy) return [];
    return Object.entries(byCcy).sort((a, b) => b[1].count - a[1].count);
  }, [transactionsSummary]);

  const selectedAccount = useMemo(
    () => accounts.find((a) => String(a.id) === String(accountId)) || null,
    [accounts, accountId],
  );

  return (
    <>
      <div className="section-head" style={{ marginBottom: 'var(--sp-3)', padding: 'var(--sp-2) 0' }}>
        <h2>
          Ledger
          {selectedAccount && (
            <span className="muted" style={{ fontWeight: 400, marginLeft: 8, fontSize: 10 }}>
              / {parseAccountLabel(selectedAccount.name).label}
            </span>
          )}
        </h2>
        <span className="label num">
          {transactionsTotal.toLocaleString('en-CA')} rows
          {selectedAccount && !selectedAccount.on_budget ? ' · off-budget' : ''}
        </span>
      </div>

      {/* Unified dense control bar */}
      <div className="ledger-controls">
        <div className="ledger-controls-row">
          <AccountPicker
            accounts={accounts}
            value={accountId}
            includeOffBudget={includeOffBudget}
            hideBalances={hideBalances}
            onChange={({ accountId: nextId, includeOffBudget: nextOff }) => {
              setAccountId(nextId);
              setSelectedAccountId(nextId);
              if (nextOff !== undefined) setIncludeOffBudget(nextOff);
              setPage(0);
            }}
          />

          <div className="seg-group" role="group" aria-label="Time window">
            {PERIODS.map((period) => (
              <button
                key={period.key}
                type="button"
                className={period.key === periodKey ? 'active' : ''}
                onClick={() => setPeriod(period)}
              >
                {period.l}
              </button>
            ))}
          </div>

          <div className="search-box">
            <Search size={12} aria-hidden="true" />
            <input
              ref={searchRef}
              type="search"
              placeholder="Search merchant, desc, memo… (/)"
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  setSearch(searchInput);
                  setPage(0);
                }
              }}
              aria-label="Search transactions"
            />
            {searchInput && (
              <button
                type="button"
                className="search-box-clear"
                aria-label="Clear search"
                onClick={() => { setSearchInput(''); setSearch(''); setPage(0); }}
              >
                <X size={11} />
              </button>
            )}
          </div>

          <select
            value={category}
            onChange={(e) => { setCategory(e.target.value); setPage(0); }}
            aria-label="Category filter"
            style={{ maxWidth: 155 }}
          >
            <option value="">All Categories</option>
            {categories.map((c) => (
              <option key={c.id} value={c.name}>{c.icon ? `${c.icon} ` : ''}{c.name}</option>
            ))}
          </select>

          <button
            type="button"
            className={cn('btn btn-sm', (advancedOpen || activeAdvancedCount > 0) ? 'btn-primary' : 'btn-ghost')}
            onClick={() => setAdvancedOpen((prev) => !prev)}
            aria-expanded={advancedOpen}
          >
            <SlidersHorizontal size={12} />
            Filters{activeAdvancedCount > 0 ? ` (${activeAdvancedCount})` : ''}
          </button>

          <div className="toolbar-spacer" />

          <div className="seg-group" role="group" aria-label="Table row density">
            {DENSITIES.map((d) => (
              <button
                key={d.key}
                type="button"
                className={density === d.key ? 'active' : ''}
                onClick={() => handleDensity(d.key)}
              >
                {d.label}
              </button>
            ))}
          </div>

          {hasAnyFilter && (
            <button type="button" className="btn btn-sm btn-ghost" onClick={clearFilters} title="Reset all filters">
              <X size={12} /> Reset
            </button>
          )}

          <button type="button" className="btn btn-sm btn-ghost" onClick={downloadCsv} title="Export filtered CSV" aria-label="Export filtered CSV">
            <Download size={12} /> CSV
          </button>

          <button
            type="button"
            className="btn btn-sm btn-primary"
            onClick={handleManualClick}
            title={manualAccounts.length === 0 ? 'Requires a manual account (create in Accounts)' : 'Add manual transaction'}
          >
            <Plus size={12} /> Manual
          </button>
        </div>

        {advancedOpen && (
          <div className="advanced-drawer">
            <label className="field-inline">
              From
              <input
                type="date"
                value={startDate}
                onChange={(e) => { setStartDate(e.target.value); setPeriodKey('custom'); setPage(0); }}
                aria-label="Start date"
              />
            </label>
            <label className="field-inline">
              To
              <input
                type="date"
                value={endDate}
                onChange={(e) => { setEndDate(e.target.value); setPeriodKey('custom'); setPage(0); }}
                aria-label="End date"
              />
            </label>
            <label className="field-inline">
              Min $
              <input
                type="number"
                placeholder="-500"
                value={amountMin}
                onChange={(e) => { setAmountMin(e.target.value); setPage(0); }}
                style={{ width: 84 }}
                aria-label="Minimum signed amount"
              />
            </label>
            <label className="field-inline">
              Max $
              <input
                type="number"
                placeholder="500"
                value={amountMax}
                onChange={(e) => { setAmountMax(e.target.value); setPage(0); }}
                style={{ width: 84 }}
                aria-label="Maximum signed amount"
              />
            </label>
            <select
              value={sourceFilter}
              onChange={(e) => { setSourceFilter(e.target.value); setPage(0); }}
              aria-label="Source filter"
            >
              <option value="">All Sources</option>
              <option value="wealthsimple">Wealthsimple</option>
              <option value="simplefin">SimpleFIN</option>
              <option value="manual">Manual</option>
              <option value="csv_td">TD CSV</option>
              <option value="csv_rbc">RBC CSV</option>
              <option value="csv_scotiabank">Scotiabank CSV</option>
              <option value="csv_bmo">BMO CSV</option>
              <option value="csv_cibc">CIBC CSV</option>
            </select>
            <select
              value={savedView}
              onChange={(e) => applySavedView(e.target.value)}
              aria-label="Saved ledger view"
            >
              <option value="">Presets…</option>
              {SAVED_VIEWS.map((view) => (
                <option key={view.key} value={view.key}>{view.label}</option>
              ))}
            </select>
            <button
              type="button"
              className={cn('toggle', includeOffBudget && 'on')}
              onClick={() => { setIncludeOffBudget(!includeOffBudget); setPage(0); }}
            >
              <div className="toggle-knob" />
              <span className="toggle-label">Incl. Off-Budget</span>
            </button>
          </div>
        )}
      </div>

      {status && (
        <div className={cn('status-box', status.type === 'error' ? 'neg' : 'pos')}>
          <span>{status.text}</span>
          <span className="flex items-center gap-2">
            {status.type === 'error' && manualAccounts.length === 0 && status.text.includes('Accounts') && (
              <button type="button" className="btn btn-sm btn-ghost" onClick={() => setView('accounts')}>
                Go to Accounts →
              </button>
            )}
            {undoState && status.type === 'success' && (
              <>
                <button type="button" className="btn btn-sm btn-ghost" onClick={undoCategoryChange} disabled={mutating}>
                  <Undo2 size={12} /> Undo
                </button>
                {!undoState.isSplitChild && (
                  <button type="button" className="btn btn-sm btn-ghost" onClick={applyCategoryToMerchant} disabled={mutating} title="Create a merchant rule so future imports use this category">
                    Always apply to this merchant
                  </button>
                )}
              </>
            )}
            <button type="button" className="icon-btn" onClick={() => setStatus(null)} aria-label="Dismiss status">
              <X size={11} />
            </button>
          </span>
        </div>
      )}

      {showManual && (
        <TransactionForm
          title="Manual Transaction"
          form={manualForm}
          setForm={setManualForm}
          accounts={manualAccounts}
          categories={categories}
          onCancel={() => setShowManual(false)}
          onSave={createManual}
          disabled={mutating}
        />
      )}

      {splitTarget && (
        <SplitForm
          transaction={splitTarget}
          categories={categories}
          onCancel={() => setSplitTarget(null)}
          onSave={async (allocations) => {
            setMutating(true);
            try {
              await api.splitTransaction(splitTarget.id, allocations);
              setSplitTarget(null);
              await refresh();
              showStatus('success', 'Transaction split into reconciled categories.');
            } catch (e) {
              showStatus('error', e.message);
            }
            setMutating(false);
          }}
          disabled={mutating}
        />
      )}

      {selected.size > 0 && (
        <div className="bulk-bar">
          <span className="selection-count">{selected.size} selected</span>
          <select defaultValue="" onChange={(e) => e.target.value && bulkCategory(e.target.value)} aria-label="Bulk category" disabled={mutating}>
            <option value="">Set Category…</option>
            {categories.map((c) => <option key={c.id} value={c.name}>{c.name}</option>)}
          </select>
          <button type="button" className="btn btn-sm btn-ghost" onClick={() => bulkMark('transfer')} disabled={mutating}>
            <ArrowLeftRight size={12} /> Transfer
          </button>
          <button type="button" className="btn btn-sm btn-ghost" onClick={() => bulkMark('other')} disabled={mutating}>
            Other
          </button>
          <button type="button" className="btn btn-sm btn-ghost" onClick={bulkDelete} disabled={mutating}>
            <Trash2 size={12} /> Delete Manual
          </button>
          <button type="button" className="btn btn-sm btn-ghost" onClick={() => setSelected(new Set())}>
            <X size={12} /> Clear
          </button>
        </div>
      )}

      {/* Filtered Summary & Flow Filter Strip */}
      {transactionsSummary && (
        <div className="summary-strip">
          <div className="summary-metrics">
            {summaryCurrencies.length > 1 ? (
              summaryCurrencies.map(([ccy, bucket]) => (
                <span key={ccy} className="summary-metric">
                  <span className="pill pill-meta">{ccy}</span>
                  <span className="neg">−{formatMoney(bucket.debit_total, ccy, hideBalances)}</span>
                  <span className="dim">/</span>
                  <span className="pos">+{formatMoney(bucket.credit_total, ccy, hideBalances)}</span>
                  <span className={cn('c', bucket.net_total >= 0 ? 'pos' : 'neg')}>
                    (net {bucket.net_total >= 0 ? '+' : '−'}{formatMoney(Math.abs(bucket.net_total), ccy, hideBalances)})
                  </span>
                </span>
              ))
            ) : (
              <>
                <span className="summary-metric">
                  <span className="k">Debits</span>
                  <span className="neg">
                    −{formatMoney(transactionsSummary.debit_total, summaryCurrencies[0]?.[0] || 'CAD', hideBalances)}
                  </span>
                  <span className="c">({transactionsSummary.debit_count})</span>
                </span>
                <span className="summary-metric">
                  <span className="k">Credits</span>
                  <span className="pos">
                    +{formatMoney(transactionsSummary.credit_total, summaryCurrencies[0]?.[0] || 'CAD', hideBalances)}
                  </span>
                  <span className="c">({transactionsSummary.credit_count})</span>
                </span>
                <span className="summary-metric">
                  <span className="k">Net</span>
                  <span className={transactionsSummary.net_total >= 0 ? 'pos' : 'neg'}>
                    {transactionsSummary.net_total >= 0 ? '+' : '−'}
                    {formatMoney(Math.abs(transactionsSummary.net_total), summaryCurrencies[0]?.[0] || 'CAD', hideBalances)}
                  </span>
                </span>
              </>
            )}
          </div>

          <div className="flow-pills" role="group" aria-label="Flow filter">
            <button
              type="button"
              className={cn('flow-pill', !flow && 'active')}
              onClick={() => { setFlow(''); setPage(0); }}
            >
              All <span className="cnt">{transactionsTotal}</span>
            </button>
            <button
              type="button"
              className={cn('flow-pill', flow === 'debit' && 'active')}
              onClick={() => { setFlow(flow === 'debit' ? '' : 'debit'); setPage(0); }}
            >
              Debits <span className="cnt">{transactionsSummary.debit_count}</span>
            </button>
            <button
              type="button"
              className={cn('flow-pill', flow === 'credit' && 'active')}
              onClick={() => { setFlow(flow === 'credit' ? '' : 'credit'); setPage(0); }}
            >
              Credits <span className="cnt">{transactionsSummary.credit_count}</span>
            </button>
            {(transactionsSummary.pending_count > 0 || flow === 'pending') && (
              <button
                type="button"
                className={cn('flow-pill', flow === 'pending' && 'active')}
                onClick={() => { setFlow(flow === 'pending' ? '' : 'pending'); setPage(0); }}
              >
                Pending <span className="cnt">{transactionsSummary.pending_count}</span>
              </button>
            )}
            {(transactionsSummary.transfer_count > 0 || flow === 'transfer') && (
              <button
                type="button"
                className={cn('flow-pill', flow === 'transfer' && 'active')}
                onClick={() => { setFlow(flow === 'transfer' ? '' : 'transfer'); setPage(0); }}
              >
                Transfers <span className="cnt">{transactionsSummary.transfer_count}</span>
              </button>
            )}
          </div>
        </div>
      )}

      {/* Dense Ledger Table */}
      <div className="table-wrap table-scroll" tabIndex={0} role="region" aria-label="Transactions ledger">
        <table className={cn('dense ledger-table', `density-${density}`)}>
          <thead>
            <tr>
              <th scope="col" style={{ width: 28, textAlign: 'center' }}>
                <input
                  type="checkbox"
                  checked={allVisibleSelected}
                  onChange={(e) => setSelected(e.target.checked ? new Set(transactions.map((t) => t.id)) : new Set())}
                  aria-label="Select visible transactions"
                />
              </th>
              <SortTh column="date" sort={sort} onSort={toggleSort} style={{ width: 92 }}>Date</SortTh>
              <SortTh column="merchant" sort={sort} onSort={toggleSort}>Merchant / Details</SortTh>
              <SortTh column="account_name" sort={sort} onSort={toggleSort} style={{ width: 170 }}>Account</SortTh>
              <SortTh column="category" sort={sort} onSort={toggleSort} style={{ width: 175 }}>Category</SortTh>
              <SortTh column="source" sort={sort} onSort={toggleSort} style={{ width: 58 }}>Src</SortTh>
              <SortTh column="debit" sort={sort} onSort={toggleSort} align="right" className="col-debit" style={{ width: 108 }}>Debit</SortTh>
              <SortTh column="credit" sort={sort} onSort={toggleSort} align="right" className="col-credit" style={{ width: 108 }}>Credit</SortTh>
              <SortTh column="currency" sort={sort} onSort={toggleSort} style={{ width: 46 }}>Ccy</SortTh>
              <th scope="col" style={{ width: 76, textAlign: 'right' }}>Meta</th>
            </tr>
          </thead>
          <tbody>
            {transactions.map((tx) => {
              const cat = categories.find((c) => c.name === tx.category);
              const isManual = tx.source === 'manual';
              const isExpanded = expandedId === tx.id;
              const isSelected = selected.has(tx.id);
              const debitVal = tx.debit != null ? tx.debit : (tx.amount < 0 ? Math.abs(tx.amount) : null);
              const creditVal = tx.credit != null ? tx.credit : (tx.amount > 0 ? tx.amount : null);
              const extraDesc = usefulDescription(tx);
              const subtitle = tx.memo || extraDesc;
              const acctParsed = parseAccountLabel(tx.account_name);
              const acctType = formatAccountType(tx.account_type);
              const srcMeta = formatSource(tx.source);
              const reasonMeta = formatCategoryReason(tx.category_reason);

              return (
                <Fragment key={tx.id}>
                  <tr
                    className={cn(
                      isSelected && 'row-selected',
                      isExpanded && 'row-expanded',
                      tx.account_on_budget === false && 'row-off-budget',
                    )}
                    onDoubleClick={() => setExpandedId(isExpanded ? null : tx.id)}
                  >
                    <td style={{ textAlign: 'center' }}>
                      <input
                        type="checkbox"
                        checked={isSelected}
                        onChange={() => toggleSelected(tx.id)}
                        aria-label={`Select ${tx.merchant}`}
                      />
                    </td>
                    <td className="num muted">{formatDateCompact(tx.date)}</td>
                    <td style={{ maxWidth: 360 }}>
                      <div className="merchant-cell">
                        <span className="merchant-primary" title={tx.description || tx.merchant}>
                          {tx.normalized_merchant || tx.merchant}
                        </span>
                        {tx.pending && <span className="pill pill-pending">PEND</span>}
                        {tx.category === 'Transfer' && <span className="pill pill-xfer">XFER</span>}
                        {tx.parent_transaction_id && <span className="pill pill-split">SPLIT</span>}
                        {tx.account_on_budget === false && <span className="pill pill-off" title="Off-budget account">OFF</span>}
                      </div>
                      {subtitle && (
                        <div className="merchant-sub" title={subtitle}>
                          {tx.memo ? `Note: ${tx.memo}` : extraDesc}
                        </div>
                      )}
                    </td>
                    <td style={{ maxWidth: 170 }}>
                      <div className="ledger-acct-cell">
                        {tx.account_type && (
                          <span className="pill pill-type" title={acctType.label}>{acctType.short}</span>
                        )}
                        {tx.account_id ? (
                          <button
                            type="button"
                            className="cell-link truncate muted"
                            title={`${tx.account_institution ? `${tx.account_institution} · ` : ''}${tx.account_name || 'Unassigned'} (click to filter)`}
                            onClick={() => {
                              const next = String(accountId) === String(tx.account_id) ? '' : String(tx.account_id);
                              setAccountId(next);
                              setSelectedAccountId(next);
                              setPage(0);
                            }}
                          >
                            {acctParsed.label}
                          </button>
                        ) : (
                          <span className="dim">Unassigned</span>
                        )}
                      </div>
                    </td>
                    <td>
                      <div className="cat-cell">
                        <select
                          value={tx.category || 'Other'}
                          onChange={(e) => handleCategoryChange(tx, e.target.value)}
                          className="cat-select"
                          disabled={mutating}
                          aria-label={`Category for ${tx.merchant}`}
                          title={`${tx.category || 'Other'} · ${reasonMeta.label}`}
                        >
                          {categories.map((c) => (
                            <option key={c.id} value={c.name}>{c.icon ? `${c.icon} ` : ''}{c.name}</option>
                          ))}
                          {!cat && tx.category && <option value={tx.category}>{tx.category}</option>}
                        </select>
                        <span className="pill pill-meta" title={reasonMeta.label}>{reasonMeta.short}</span>
                      </div>
                    </td>
                    <td>
                      <span className="pill pill-meta" title={`Source: ${srcMeta.label}`}>
                        {srcMeta.short}
                      </span>
                    </td>
                    <td className={cn('num r col-debit', debitVal !== null ? 'has-val' : 'col-empty')}>
                      {debitVal !== null ? formatMoney(debitVal, tx.currency, hideBalances) : '—'}
                    </td>
                    <td className={cn('num r col-credit', creditVal !== null ? 'has-val' : 'col-empty')}>
                      {creditVal !== null ? formatMoney(creditVal, tx.currency, hideBalances) : '—'}
                    </td>
                    <td className="num muted">{tx.currency || 'CAD'}</td>
                    <td>
                      <div className="row-actions">
                        {isManual && tx.parent_transaction_id && (
                          <button
                            type="button"
                            className="icon-btn"
                            onClick={() => handleUnsplit(tx)}
                            title="Unsplit transaction"
                            aria-label="Unsplit transaction"
                            disabled={mutating}
                          >
                            <Undo2 size={12} />
                          </button>
                        )}
                        {isManual && !tx.parent_transaction_id && (
                          <>
                            <button
                              type="button"
                              className="icon-btn"
                              onClick={() => setSplitTarget(tx)}
                              title="Split transaction"
                              aria-label="Split transaction"
                              disabled={mutating}
                            >
                              <Split size={12} />
                            </button>
                            <button
                              type="button"
                              className="icon-btn"
                              onClick={() => setEditing({ ...tx })}
                              title="Edit transaction"
                              aria-label="Edit transaction"
                            >
                              <Edit2 size={12} />
                            </button>
                            <button
                              type="button"
                              className="icon-btn"
                              onClick={() => deleteManual(tx)}
                              title="Delete transaction"
                              aria-label="Delete transaction"
                              disabled={mutating}
                            >
                              <Trash2 size={12} />
                            </button>
                          </>
                        )}
                        <button
                          type="button"
                          className={cn('icon-btn', isExpanded && 'active')}
                          onClick={() => setExpandedId(isExpanded ? null : tx.id)}
                          title={isExpanded ? 'Hide metadata' : 'Inspect full metadata'}
                          aria-label={isExpanded ? 'Hide transaction metadata' : 'Inspect transaction metadata'}
                          aria-expanded={isExpanded}
                        >
                          {isExpanded ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
                        </button>
                      </div>
                    </td>
                  </tr>

                  {isExpanded && (
                    <tr className="tx-detail-row">
                      <td colSpan={10}>
                        <div className="tx-detail-grid">
                          <div className="tx-detail-item">
                            <div className="k">Raw Merchant</div>
                            <div className="v num">{tx.merchant || '—'}</div>
                          </div>
                          {tx.normalized_merchant && tx.normalized_merchant !== tx.merchant && (
                            <div className="tx-detail-item">
                              <div className="k">Normalized</div>
                              <div className="v">{tx.normalized_merchant}</div>
                            </div>
                          )}
                          <div className="tx-detail-item span-2">
                            <div className="k">Full Description</div>
                            <div className="v">{tx.description || '—'}</div>
                          </div>
                          {tx.memo && (
                            <div className="tx-detail-item span-2">
                              <div className="k">Memo</div>
                              <div className="v">{tx.memo}</div>
                            </div>
                          )}
                          <div className="tx-detail-item">
                            <div className="k">Account</div>
                            <div className="v">
                              {tx.account_institution ? `${tx.account_institution} · ` : ''}
                              {tx.account_name || 'Unassigned'}
                              {' '}({acctType.label} · {tx.account_on_budget === false ? 'Off-budget' : 'On-budget'})
                            </div>
                          </div>
                          <div className="tx-detail-item">
                            <div className="k">Classification</div>
                            <div className="v">
                              {tx.category || 'Other'} · {reasonMeta.label}
                            </div>
                          </div>
                          <div className="tx-detail-item">
                            <div className="k">Status &amp; Source</div>
                            <div className="v num">
                              {tx.pending ? 'PENDING' : 'POSTED'} · {srcMeta.label} · TX #{tx.id}
                              {tx.split_group_id ? ` · split ${tx.split_group_id.slice(0, 8)}` : ''}
                            </div>
                          </div>
                          <div className="tx-detail-item">
                            <div className="k">Signed Amount / Imported</div>
                            <div className="v num">
                              {tx.amount >= 0 ? '+' : '−'}{formatMoney(Math.abs(tx.amount), tx.currency, hideBalances)} {tx.currency}
                              {tx.created_at ? ` · added ${formatDateCompact(tx.created_at)}` : ''}
                            </div>
                          </div>
                        </div>
                      </td>
                    </tr>
                  )}
                </Fragment>
              );
            })}
          </tbody>

          {transactions.length > 0 && (
            <tfoot>
              <tr>
                <td colSpan={6} className="muted">
                  {pageCount > 1
                    ? `Page subtotal (${transactions.length} of ${transactionsTotal.toLocaleString('en-CA')} rows)`
                    : `Total (${transactions.length} rows)`}
                  {pageTotals.mixed ? ' · Mixed currencies' : ''}
                </td>
                <td className="num r neg col-debit">
                  {pageTotals.mixed
                    ? '—'
                    : (pageTotals.debit > 0 ? formatMoney(pageTotals.debit, pageTotals.currency || 'CAD', hideBalances) : '—')}
                </td>
                <td className="num r pos col-credit">
                  {pageTotals.mixed
                    ? '—'
                    : (pageTotals.credit > 0 ? formatMoney(pageTotals.credit, pageTotals.currency || 'CAD', hideBalances) : '—')}
                </td>
                <td className="num muted">{pageTotals.currency || 'MIX'}</td>
                <td />
              </tr>
            </tfoot>
          )}
        </table>

        {transactionsLoading && <div className="loading label" style={{ padding: 'var(--sp-4)' }}>Loading…</div>}
        {!transactionsLoading && transactions.length === 0 && (
          <div className="label" style={{ padding: 'var(--sp-5)' }}>Quiet lake — no transactions match.</div>
        )}
      </div>

      {/* Dense pagination bar */}
      <div className="pager">
        <span className="muted">
          {transactionsTotal > 0
            ? `Showing ${rangeStart.toLocaleString('en-CA')}–${rangeEnd.toLocaleString('en-CA')} of ${transactionsTotal.toLocaleString('en-CA')}`
            : '0 transactions'}
        </span>

        <div className="pager-actions">
          <div className="seg-group" role="group" aria-label="Rows per page">
            {PAGE_SIZES.map((sz) => (
              <button
                key={sz}
                type="button"
                className={pageSize === sz ? 'active' : ''}
                onClick={() => { setPageSize(sz); setPage(0); }}
              >
                {sz}
              </button>
            ))}
          </div>

          <button type="button" className="btn btn-sm btn-ghost" disabled={page === 0} onClick={() => setPage(0)}>«</button>
          <button type="button" className="btn btn-sm btn-ghost" disabled={page === 0} onClick={() => setPage((p) => Math.max(0, p - 1))}>Prev</button>
          <span className="num muted" style={{ padding: '0 4px' }}>{page + 1} / {pageCount}</span>
          <button type="button" className="btn btn-sm btn-ghost" disabled={page + 1 >= pageCount} onClick={() => setPage((p) => p + 1)}>Next</button>
          <button type="button" className="btn btn-sm btn-ghost" disabled={page + 1 >= pageCount} onClick={() => setPage(pageCount - 1)}>»</button>
        </div>
      </div>

      {editing && (
        <TransactionForm
          title="Edit Manual Transaction"
          form={editing}
          setForm={setEditing}
          accounts={manualAccounts}
          categories={categories}
          onCancel={() => setEditing(null)}
          onSave={saveEdit}
          disabled={mutating}
        />
      )}
    </>
  );
}

function TransactionForm({ title, form, setForm, accounts, categories, onCancel, onSave, disabled = false }) {
  const [suggestions, setSuggestions] = useState([]);
  const lookupSuggestions = async () => {
    if (!form.merchant?.trim()) {
      setSuggestions([]);
      return;
    }
    try {
      const data = await api.getCategorySuggestions(form.merchant);
      setSuggestions(data.suggestions || []);
    } catch {
      setSuggestions([]);
    }
  };

  return (
    <div className="block mb-4 ledger-form">
      <div className="block-title">{title}</div>
      <input type="date" value={form.date || ''} onChange={(e) => setForm((f) => ({ ...f, date: e.target.value }))} />
      <input placeholder="MERCHANT" value={form.merchant || ''} onChange={(e) => setForm((f) => ({ ...f, merchant: e.target.value }))} onBlur={lookupSuggestions} />
      <input type="number" step="0.01" placeholder="AMOUNT (-debit)" value={form.amount ?? ''} onChange={(e) => setForm((f) => ({ ...f, amount: e.target.value }))} />
      <select value={form.account_id || ''} onChange={(e) => setForm((f) => ({ ...f, account_id: e.target.value }))}>
        <option value="">MANUAL ACCOUNT</option>
        {accounts.map((a) => <option key={a.id} value={a.id}>{a.institution} · {a.name}</option>)}
      </select>
      <select value={form.category || 'Other'} onChange={(e) => setForm((f) => ({ ...f, category: e.target.value }))}>
        {categories.map((c) => <option key={c.id} value={c.name}>{c.name}</option>)}
      </select>
      {suggestions.length > 0 && (
        <div className="diagnostic-label" style={{ gridColumn: '1 / -1' }}>
          Suggested: {suggestions.map((suggestion) => (
            <button key={suggestion.category} type="button" className="chip" style={{ marginLeft: 6 }} onMouseDown={() => setForm((f) => ({ ...f, category: suggestion.category }))}>
              {suggestion.category}
            </button>
          ))}
        </div>
      )}
      <input placeholder="CCY" value={form.currency || 'CAD'} maxLength={3} onChange={(e) => setForm((f) => ({ ...f, currency: e.target.value.toUpperCase() }))} />
      <input placeholder="MEMO" value={form.memo || ''} onChange={(e) => setForm((f) => ({ ...f, memo: e.target.value }))} />
      <div className="form-actions">
        <button type="button" className="btn btn-sm btn-primary" onClick={onSave} disabled={disabled}><Save size={13} /> Save</button>
        <button type="button" className="btn btn-sm btn-ghost" onClick={onCancel} disabled={disabled}><X size={13} /> Cancel</button>
      </div>
    </div>
  );
}

function SplitForm({ transaction, categories, onCancel, onSave, disabled }) {
  const [allocations, setAllocations] = useState([
    { category: transaction.category || 'Other', amount: (transaction.amount / 2).toFixed(2) },
    { category: 'Other', amount: (transaction.amount - transaction.amount / 2).toFixed(2) },
  ]);
  const total = allocations.reduce((sum, allocation) => sum + (parseFloat(allocation.amount) || 0), 0);
  const expected = Number(transaction.amount || 0);
  const valid = Math.abs(total - expected) < 0.005 && allocations.every((allocation) => allocation.category && parseFloat(allocation.amount));

  return (
    <div className="block mb-4" style={{ maxWidth: 720 }}>
      <div className="block-title">Split {transaction.merchant} · {expected.toFixed(2)} {transaction.currency}</div>
      {allocations.map((allocation, index) => (
        <div className="flex gap-2 mb-2" key={index}>
          <select value={allocation.category} onChange={(event) => setAllocations((items) => items.map((item, i) => i === index ? { ...item, category: event.target.value } : item))}>
            {categories.map((category) => <option key={category.id} value={category.name}>{category.name}</option>)}
          </select>
          <input type="number" step="0.01" value={allocation.amount} onChange={(event) => setAllocations((items) => items.map((item, i) => i === index ? { ...item, amount: event.target.value } : item))} aria-label={`Split amount ${index + 1}`} />
          {allocations.length > 2 && <button type="button" className="icon-btn" onClick={() => setAllocations((items) => items.filter((_, i) => i !== index))} aria-label="Remove split allocation"><X size={13} /></button>}
        </div>
      ))}
      <div className={cn('num', valid ? 'pos' : 'neg')} style={{ fontSize: 11 }}>Allocated {total.toFixed(2)} / {expected.toFixed(2)}</div>
      <div className="form-actions mt-3">
        <button type="button" className="btn btn-sm btn-ghost" onClick={() => setAllocations((items) => [...items, { category: 'Other', amount: '0' }])} disabled={disabled}>+ Allocation</button>
        <button type="button" className="btn btn-sm btn-primary" onClick={() => onSave(allocations.map((allocation) => ({ ...allocation, amount: parseFloat(allocation.amount) })))} disabled={disabled || !valid}><Save size={13} /> Split</button>
        <button type="button" className="btn btn-sm btn-ghost" onClick={onCancel} disabled={disabled}>Cancel</button>
      </div>
    </div>
  );
}
