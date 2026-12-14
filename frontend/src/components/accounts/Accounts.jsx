import { useEffect, useMemo, useState } from 'react';
import { ArrowUpRight, Search, X } from 'lucide-react';
import { api } from '../../api/client';
import { useStore } from '../../store/ledger';
import {
  cn,
  formatDateCompact,
  formatMoney,
  formatSource,
  parseAccountLabel,
} from '../../utils/format';
import SortTh from '../common/SortTh';

const TYPE_LABELS = {
  chequing: 'CHEQUING',
  savings: 'SAVINGS',
  credit_card: 'CREDIT CARD',
  tfsa: 'TFSA',
  rrsp: 'RRSP',
  fhsa: 'FHSA',
  margin: 'NON-REG',
  crypto: 'CRYPTO',
  other: 'OTHER',
};

const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' });

function syncStatus(acct) {
  if (!acct.source || acct.source === 'manual' || !acct.source.startsWith('simplefin')) {
    return { color: 'var(--ink-3)', label: 'Static — CSV / manual import', symbol: '○' };
  }
  if (!acct.simplefin_account_present) {
    return { color: 'var(--neg)', label: 'Account missing from SimpleFIN', symbol: '●' };
  }
  if (acct.last_sync_error) {
    return { color: 'var(--neg)', label: `Sync error: ${acct.last_sync_error}`, symbol: '●' };
  }
  if (acct.stale_reason) {
    return { color: 'var(--warn)', label: `Stale: ${acct.stale_reason}`, symbol: '●' };
  }
  if (acct.last_sync_at) {
    return { color: 'var(--pos)', label: 'Synced', symbol: '●' };
  }
  return { color: 'var(--ink-3)', label: 'Never synced', symbol: '○' };
}

export default function Accounts() {
  const [accounts, setAccounts] = useState(null);
  const [error, setError] = useState(null);
  const [status, setStatus] = useState(null);
  const [mutating, setMutating] = useState(false);
  const [showAdd, setShowAdd] = useState(false);
  const [scope, setScope] = useState('all');
  const [search, setSearch] = useState('');
  const [sort, setSort] = useState({ by: 'balance', dir: 'desc' });
  const [newAcct, setNewAcct] = useState({ name: '', institution: '', account_type: 'chequing', currency: 'CAD', on_budget: true });
  const hideBalances = useStore((s) => s.hideBalances);
  const pushToast = useStore((s) => s.pushToast);
  const jumpToLedger = useStore((s) => s.jumpToLedger);

  const load = () => {
    api.getAccounts()
      .then((d) => setAccounts(d.accounts || []))
      .catch((e) => setError(e.message));
  };

  useEffect(() => { load(); }, []);

  const handleAddAccount = async (e) => {
    e.preventDefault();
    setMutating(true);
    setStatus(null);
    try {
      await api.createAccount(newAcct);
      setShowAdd(false);
      setNewAcct({ name: '', institution: '', account_type: 'chequing', currency: 'CAD', on_budget: true });
      load();
      setStatus({ type: 'success', text: 'Manual account created.' });
      pushToast({ text: 'Manual account created.' });
    } catch (e) {
      setStatus({ type: 'error', text: `Error creating account: ${e.message}` });
      pushToast({ type: 'error', text: `Error creating account: ${e.message}` });
    }
    setMutating(false);
  };

  const toggleBudget = async (id, currentVal) => {
    setMutating(true);
    setStatus(null);
    try {
      await api.updateAccount(id, { on_budget: !currentVal });
      load();
      setStatus({ type: 'success', text: `Budget scope ${currentVal ? 'disabled' : 'enabled'}.` });
      pushToast({ text: `Budget scope ${currentVal ? 'disabled' : 'enabled'}.` });
    } catch (e) {
      setStatus({ type: 'error', text: `Error updating account: ${e.message}` });
      pushToast({ type: 'error', text: `Error updating account: ${e.message}` });
    }
    setMutating(false);
  };

  const deleteAccount = async (id, name) => {
    if (!window.confirm(`Delete "${name}" and all its transactions/holdings? This cannot be undone.`)) return;
    setMutating(true);
    setStatus(null);
    try {
      await api.deleteAccount(id);
      load();
      setStatus({ type: 'success', text: 'Account deleted.' });
      pushToast({ text: 'Account deleted.' });
    } catch (e) {
      setStatus({ type: 'error', text: `Error deleting account: ${e.message}` });
      pushToast({ type: 'error', text: `Error deleting account: ${e.message}` });
    }
    setMutating(false);
  };

  const toggleSort = (col) => {
    setSort((curr) => (curr.by === col && curr.dir === 'desc' ? { by: col, dir: 'asc' } : { by: col, dir: 'desc' }));
  };

  const { byInstitution, totals, grossAssets } = useMemo(() => {
    const list = accounts || [];
    const needle = search.trim().toLowerCase();
    const filtered = list.filter((a) => {
      if (scope === 'budget' && !a.on_budget) return false;
      if (scope === 'off' && a.on_budget) return false;
      if (needle) {
        const hay = `${a.name} ${a.institution} ${a.account_type} ${a.currency} ${a.source}`.toLowerCase();
        if (!hay.includes(needle)) return false;
      }
      return true;
    });

    const factor = sort.dir === 'asc' ? 1 : -1;
    const textCols = new Set(['name', 'account_type', 'source', 'currency', 'latest_transaction_date']);
    const sorted = [...filtered].sort((a, b) => {
      if (textCols.has(sort.by)) {
        return factor * collator.compare(a[sort.by] || '', b[sort.by] || '');
      }
      if (sort.by === 'on_budget') {
        return factor * ((a.on_budget ? 1 : 0) - (b.on_budget ? 1 : 0));
      }
      return factor * ((Number(a[sort.by]) || 0) - (Number(b[sort.by]) || 0));
    });

    const grouped = {};
    sorted.forEach((a) => {
      const inst = a.institution || 'Unknown';
      (grouped[inst] ||= []).push(a);
    });

    const gross = list.reduce((s, a) => s + Math.max(0, a.balance || 0), 0);
    const computedTotals = {
      total: list.reduce((s, a) => s + (a.balance || 0), 0),
      cash: list.filter((a) => ['chequing', 'savings'].includes(a.account_type)).reduce((s, a) => s + (a.balance || 0), 0),
      credit: list.filter((a) => a.account_type === 'credit_card').reduce((s, a) => s + (a.balance || 0), 0),
      registered: list.filter((a) => ['tfsa', 'rrsp', 'fhsa'].includes(a.account_type)).reduce((s, a) => s + (a.balance || 0), 0),
      nonReg: list.filter((a) => ['margin', 'crypto', 'other'].includes(a.account_type)).reduce((s, a) => s + (a.balance || 0), 0),
      budgetCount: list.filter((a) => a.on_budget).length,
      offCount: list.filter((a) => !a.on_budget).length,
    };
    return { byInstitution: grouped, totals: computedTotals, grossAssets: gross };
  }, [accounts, scope, search, sort]);

  if (error) return (
    <div className="block" style={{ borderColor: 'var(--neg)' }}>
      <div className="label neg">Error</div>
      <div className="num" style={{ fontSize: 12, marginTop: 6 }}>{error}</div>
    </div>
  );

  if (accounts === null) return <div className="loading label">Loading…</div>;
  if (accounts.length === 0 && !showAdd) return (
    <div style={{ padding: 'var(--sp-8) 0', textAlign: 'center' }}>
      <div className="label mb-3">No Accounts</div>
      <h2 style={{ fontFamily: 'var(--font-mono)', fontSize: 24, fontWeight: 700, marginBottom: 'var(--sp-4)' }}>
        Connect a bank or import a CSV.
      </h2>
      <button type="button" className="btn btn-primary" onClick={() => setShowAdd(true)}>+ ADD MANUAL ACCOUNT</button>
    </div>
  );

  return (
    <>
      <div className="hero-stat" style={{ padding: 'var(--sp-4)', marginBottom: 'var(--sp-4)' }}>
        <div className="hero-stat-top">
          <div className="l">Total Balance · {accounts.length} Accounts</div>
          <button
            type="button"
            className="btn btn-sm btn-ghost"
            onClick={() => setShowAdd(!showAdd)}
          >
            {showAdd ? 'Cancel' : '+ Add Manual Account'}
          </button>
        </div>
        <div className="v" style={{ fontSize: 44 }}>{formatMoney(totals.total, 'CAD', hideBalances)}</div>
        <div className="d muted" style={{ marginTop: 'var(--sp-2)', paddingTop: 'var(--sp-2)' }}>
          {totals.budgetCount} on-budget · {totals.offCount} off-budget · {Object.keys(byInstitution).length} institution{Object.keys(byInstitution).length === 1 ? '' : 's'}
        </div>
      </div>

      {showAdd && (
        <div className="block mb-4" style={{ maxWidth: 640 }}>
          <div className="block-title">Create Manual Account</div>
          <form onSubmit={handleAddAccount} className="grid-2" style={{ border: 'none', padding: 0 }}>
            <div style={{ border: 'none', padding: '0 var(--sp-4) var(--sp-3) 0' }}>
              <div className="label mb-2">Account Name</div>
              <input
                required
                placeholder="e.g. My Savings"
                value={newAcct.name}
                onChange={(e) => setNewAcct({ ...newAcct, name: e.target.value })}
              />
            </div>
            <div style={{ border: 'none', padding: '0 0 var(--sp-3) 0' }}>
              <div className="label mb-2">Institution</div>
              <input
                required
                placeholder="e.g. TD Bank"
                value={newAcct.institution}
                onChange={(e) => setNewAcct({ ...newAcct, institution: e.target.value })}
              />
            </div>
            <div style={{ border: 'none', padding: '0 var(--sp-4) 0 0' }}>
              <div className="label mb-2">Type</div>
              <select
                value={newAcct.account_type}
                onChange={(e) => setNewAcct({ ...newAcct, account_type: e.target.value })}
              >
                {Object.entries(TYPE_LABELS).map(([k, v]) => (
                  <option key={k} value={k}>{v}</option>
                ))}
              </select>
            </div>
            <div style={{ border: 'none', padding: 0, display: 'flex', alignItems: 'flex-end', gap: 'var(--sp-3)' }}>
              <div style={{ flex: 1 }}>
                <div className="label mb-2">Currency</div>
                <input
                  required
                  value={newAcct.currency}
                  onChange={(e) => setNewAcct({ ...newAcct, currency: e.target.value.toUpperCase() })}
                />
              </div>
              <button type="submit" className="btn btn-primary" style={{ height: 34 }} disabled={mutating}>Create</button>
            </div>
          </form>
        </div>
      )}

      {status && (
        <div className={cn('status-box', status.type === 'error' ? 'neg' : 'pos')}>
          <span>{status.text}</span>
          <button type="button" className="icon-btn" onClick={() => setStatus(null)} aria-label="Dismiss">
            <X size={11} />
          </button>
        </div>
      )}

      <div className="kpi-row" style={{ marginBottom: 'var(--sp-4)' }}>
        <Kpi label="Cash" value={formatMoney(totals.cash, 'CAD', hideBalances)} />
        <Kpi label="Credit" value={formatMoney(totals.credit, 'CAD', hideBalances)} neg={totals.credit < 0} />
        <Kpi label="Registered (TFSA/RRSP/FHSA)" value={formatMoney(totals.registered, 'CAD', hideBalances)} />
        <Kpi label="Non-Reg & Crypto" value={formatMoney(totals.nonReg, 'CAD', hideBalances)} />
      </div>

      {/* Filter & search bar */}
      <div className="ledger-controls">
        <div className="ledger-controls-row">
          <div className="seg-group" role="group" aria-label="Account scope">
            <button type="button" className={scope === 'all' ? 'active' : ''} onClick={() => setScope('all')}>
              All ({accounts.length})
            </button>
            <button type="button" className={scope === 'budget' ? 'active' : ''} onClick={() => setScope('budget')}>
              On-Budget ({totals.budgetCount})
            </button>
            <button type="button" className={scope === 'off' ? 'active' : ''} onClick={() => setScope('off')}>
              Off-Budget ({totals.offCount})
            </button>
          </div>

          <div className="search-box">
            <Search size={12} aria-hidden="true" />
            <input
              type="search"
              placeholder="Filter accounts, IDs, types…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              aria-label="Filter accounts"
            />
            {search && (
              <button type="button" className="search-box-clear" onClick={() => setSearch('')} aria-label="Clear search">
                <X size={11} />
              </button>
            )}
          </div>
        </div>
      </div>

      {Object.entries(byInstitution).map(([inst, items]) => {
        const instTotal = items.reduce((s, a) => s + (a.balance || 0), 0);
        const instTxs = items.reduce((s, a) => s + (a.transaction_count || 0), 0);
        const instHoldings = items.reduce((s, a) => s + (a.holding_count || 0), 0);
        return (
          <div className="section" key={inst}>
            <div className="section-head" style={{ padding: 'var(--sp-2) 0', marginBottom: 'var(--sp-2)' }}>
              <h2>{inst}</h2>
              <span className="label num">{items.length} accts · {instTxs.toLocaleString('en-CA')} txns</span>
            </div>
            <div className="table-wrap" tabIndex={0} role="region" aria-label={`${inst} accounts`}>
              <table className="dense">
                <thead>
                  <tr>
                    <th scope="col" style={{ width: 22 }} aria-label="Sync status" />
                    <SortTh column="name" sort={sort} onSort={toggleSort}>Account</SortTh>
                    <SortTh column="source" sort={sort} onSort={toggleSort} style={{ width: 62 }}>Src</SortTh>
                    <SortTh column="account_type" sort={sort} onSort={toggleSort} style={{ width: 112 }}>Type</SortTh>
                    <SortTh column="transaction_count" sort={sort} onSort={toggleSort} align="right" style={{ width: 68 }}>Txns</SortTh>
                    <SortTh column="holding_count" sort={sort} onSort={toggleSort} align="right" style={{ width: 64 }}>Pos</SortTh>
                    <SortTh column="latest_transaction_date" sort={sort} onSort={toggleSort} style={{ width: 92 }}>Last Tx</SortTh>
                    <SortTh column="balance" sort={sort} onSort={toggleSort} align="right" style={{ width: 122 }}>Balance</SortTh>
                    <th scope="col" className="r" style={{ width: 88 }}>Share</th>
                    <SortTh column="currency" sort={sort} onSort={toggleSort} style={{ width: 44 }}>Ccy</SortTh>
                    <SortTh column="on_budget" sort={sort} onSort={toggleSort} style={{ width: 72 }}>Budget</SortTh>
                    <th scope="col" className="r" style={{ width: 82 }}>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((a) => {
                    const sync = syncStatus(a);
                    const parsed = parseAccountLabel(a.name);
                    const src = formatSource(a.source);
                    const sharePct = grossAssets > 0 && a.balance > 0 ? (a.balance / grossAssets) * 100 : 0;
                    return (
                      <tr key={a.id} className={cn(!a.on_budget && 'row-off-budget')}>
                        <td style={{ textAlign: 'center', paddingRight: 0 }}>
                          <span title={sync.label} style={{ color: sync.color, fontSize: 9, fontFamily: 'var(--font-mono)' }}>
                            {sync.symbol}
                          </span>
                        </td>
                        <td>
                          <div className="ledger-acct-cell">
                            <button
                              type="button"
                              className="cell-link"
                              style={{ fontWeight: 500 }}
                              title={`${a.name} — open ledger`}
                              onClick={() => jumpToLedger({ accountId: String(a.id), days: 365, periodKey: '365' })}
                            >
                              {parsed.label}
                            </button>
                            {parsed.code && <span className="pill pill-meta">{parsed.code}</span>}
                          </div>
                        </td>
                        <td><span className="pill pill-meta" title={src.label}>{src.short}</span></td>
                        <td className="muted num" style={{ fontSize: 10 }}>
                          <select
                            value={a.account_type || 'other'}
                            aria-label={`Account type for ${a.name}`}
                            onChange={(e) => {
                              setMutating(true);
                              api.updateAccount(a.id, { account_type: e.target.value })
                                .then(() => {
                                  load();
                                  setStatus({ type: 'success', text: 'Account type updated.' });
                                  pushToast({ text: 'Account type updated.' });
                                })
                                .catch((err) => {
                                  setStatus({ type: 'error', text: `Error updating account: ${err.message || err}` });
                                  pushToast({ type: 'error', text: `Error updating account: ${err.message || err}` });
                                })
                                .finally(() => setMutating(false));
                            }}
                            className="cat-select"
                            style={{ fontSize: 10, textTransform: 'uppercase' }}
                          >
                            {Object.entries(TYPE_LABELS).map(([k, v]) => (
                              <option key={k} value={k}>{v}</option>
                            ))}
                          </select>
                        </td>
                        <td className="num r muted">
                          {a.transaction_count ? a.transaction_count.toLocaleString('en-CA') : '—'}
                        </td>
                        <td className="num r muted">
                          {a.holding_count ? a.holding_count.toLocaleString('en-CA') : '—'}
                        </td>
                        <td className="num muted">
                          {a.latest_transaction_date ? formatDateCompact(a.latest_transaction_date) : '—'}
                        </td>
                        <td className={cn('num r', a.balance < 0 && 'neg')} style={{ fontWeight: 500 }}>
                          {formatMoney(a.balance, a.currency, hideBalances)}
                        </td>
                        <td className="num r muted">
                          {sharePct > 0 ? (
                            <>
                              {sharePct.toFixed(1)}%
                              <span className="mini-bar" aria-hidden="true">
                                <span style={{ width: `${Math.min(100, sharePct)}%` }} />
                              </span>
                            </>
                          ) : '—'}
                        </td>
                        <td className="num muted">{a.currency}</td>
                        <td>
                          <button
                            type="button"
                            className={cn('pill', a.on_budget ? 'pill-xfer' : 'pill-off')}
                            style={{ cursor: 'pointer' }}
                            onClick={() => toggleBudget(a.id, a.on_budget)}
                            disabled={mutating}
                            title={a.on_budget ? 'On-budget (click to exclude from spending)' : 'Off-budget (click to include in budget)'}
                          >
                            {a.on_budget ? 'ON' : 'OFF'}
                          </button>
                        </td>
                        <td>
                          <div className="row-actions">
                            <button
                              type="button"
                              className="icon-btn"
                              title="Open ledger for this account"
                              aria-label={`View transactions for ${a.name}`}
                              onClick={() => jumpToLedger({ accountId: String(a.id), days: 365, periodKey: '365' })}
                            >
                              <ArrowUpRight size={12} />
                            </button>
                            <button
                              type="button"
                              className="btn btn-sm btn-ghost neg"
                              style={{ padding: '1px 6px', fontSize: 9.5 }}
                              onClick={() => deleteAccount(a.id, a.name)}
                              disabled={mutating}
                            >
                              Del
                            </button>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
                <tfoot>
                  <tr>
                    <td colSpan={4} className="muted">Subtotal ({items.length} accounts)</td>
                    <td className="num r muted">{instTxs.toLocaleString('en-CA')}</td>
                    <td className="num r muted">{instHoldings > 0 ? instHoldings.toLocaleString('en-CA') : '—'}</td>
                    <td />
                    <td className={cn('num r', instTotal < 0 && 'neg')}>
                      {formatMoney(instTotal, 'CAD', hideBalances)}
                    </td>
                    <td colSpan={4} />
                  </tr>
                </tfoot>
              </table>
            </div>
          </div>
        );
      })}
    </>
  );
}

function Kpi({ label, value, neg = false }) {
  return (
    <div className="kpi">
      <div className="l">{label}</div>
      <div className={cn('v', neg && 'neg')}>{value}</div>
    </div>
  );
}
