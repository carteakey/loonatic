import { useEffect, useMemo, useState } from 'react';
import { Search, X } from 'lucide-react';
import { useStore } from '../../store/ledger';
import { api } from '../../api/client';
import {
  cn,
  formatAccountType,
  formatDateFull,
  formatMoney,
  formatQuantity,
  parseAccountLabel,
} from '../../utils/format';
import AccountPicker from '../common/AccountPicker';
import SortTh from '../common/SortTh';

const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' });

export default function Holdings() {
  const { holdings, holdingsLoading, fetchHoldings, hideBalances, jumpToLedger } = useStore();
  const [dates, setDates] = useState([]);
  const [asOf, setAsOf] = useState('');
  const [accounts, setAccounts] = useState([]);
  const [accountId, setAccountId] = useState('');
  const [currencyFilter, setCurrencyFilter] = useState('ALL');
  const [groupByTicker, setGroupByTicker] = useState(false);
  const [search, setSearch] = useState('');
  const [sort, setSort] = useState({ by: 'market_value', dir: 'desc' });

  useEffect(() => {
    api.getHoldingsDates()
      .then((d) => {
        const list = d?.dates || [];
        setDates(list);
        if (list.length > 0 && !asOf) setAsOf(list[0].date);
      })
      .catch(() => {});
    api.getAccounts().then((d) => setAccounts(d.accounts || [])).catch(() => {});
  }, []);

  useEffect(() => {
    fetchHoldings(asOf || undefined);
  }, [asOf]);

  const rawItems = holdings?.holdings || [];

  // Build account list scoped to accounts present in this snapshot (with exact snapshot position counts)
  const snapshotAccounts = useMemo(() => {
    const counts = new Map();
    for (const h of rawItems) {
      if (h.account_id) counts.set(h.account_id, (counts.get(h.account_id) || 0) + 1);
    }
    return accounts
      .filter((a) => counts.has(a.id))
      .map((a) => ({ ...a, holding_count: counts.get(a.id) || 0 }));
  }, [accounts, rawItems]);

  const currencies = useMemo(() => {
    const set = new Set(rawItems.map((h) => (h.currency || 'CAD').toUpperCase()));
    return [...set].sort();
  }, [rawItems]);

  const filteredLines = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return rawItems.filter((h) => {
      if (accountId && String(h.account_id) !== String(accountId)) return false;
      const ccy = (h.currency || 'CAD').toUpperCase();
      if (currencyFilter !== 'ALL' && ccy !== currencyFilter) return false;
      if (needle) {
        const hay = `${h.ticker || ''} ${h.asset_name || ''} ${h.account_name || ''} ${h.account_type || ''}`.toLowerCase();
        if (!hay.includes(needle)) return false;
      }
      return true;
    });
  }, [rawItems, accountId, currencyFilter, search]);

  const displayRows = useMemo(() => {
    let list;
    if (!groupByTicker) {
      list = filteredLines.map((h) => {
        const qty = Number(h.quantity) || 0;
        const book = Number(h.book_value) || 0;
        const market = Number(h.market_value) || 0;
        return {
          key: `h-${h.id}`,
          ticker: h.ticker || '—',
          asset_name: h.asset_name || '',
          account_id: h.account_id,
          account_name: h.account_name || '',
          account_type: h.account_type,
          account_count: 1,
          quantity: qty,
          avg_cost: qty > 0 ? book / qty : 0,
          unit_price: qty > 0 ? market / qty : 0,
          book_value: book,
          market_value: market,
          gain_loss: Number(h.gain_loss ?? (market - book)),
          gain_pct: Number(h.gain_pct ?? (book ? ((market - book) / book) * 100 : 0)),
          currency: (h.currency || 'CAD').toUpperCase(),
        };
      });
    } else {
      const map = new Map();
      for (const h of filteredLines) {
        const ccy = (h.currency || 'CAD').toUpperCase();
        const groupKey = `${(h.ticker || h.asset_name || 'UNKNOWN').toUpperCase()}::${ccy}`;
        let acc = map.get(groupKey);
        if (!acc) {
          acc = {
            key: groupKey,
            ticker: h.ticker || '—',
            asset_name: h.asset_name || '',
            accountIds: new Set(),
            accountNames: new Set(),
            quantity: 0,
            book_value: 0,
            market_value: 0,
            currency: ccy,
          };
          map.set(groupKey, acc);
        }
        if (h.account_id) acc.accountIds.add(h.account_id);
        if (h.account_name) acc.accountNames.add(parseAccountLabel(h.account_name).label);
        acc.quantity += Number(h.quantity) || 0;
        acc.book_value += Number(h.book_value) || 0;
        acc.market_value += Number(h.market_value) || 0;
      }
      list = [...map.values()].map((acc) => {
        const gain = acc.market_value - acc.book_value;
        const acctNames = [...acc.accountNames];
        return {
          key: acc.key,
          ticker: acc.ticker,
          asset_name: acc.asset_name,
          account_id: acc.accountIds.size === 1 ? [...acc.accountIds][0] : null,
          account_name: acctNames.length === 1 ? acctNames[0] : `${acc.accountIds.size} accounts`,
          account_names_title: acctNames.join(', '),
          account_type: null,
          account_count: acc.accountIds.size,
          quantity: acc.quantity,
          avg_cost: acc.quantity > 0 ? acc.book_value / acc.quantity : 0,
          unit_price: acc.quantity > 0 ? acc.market_value / acc.quantity : 0,
          book_value: acc.book_value,
          market_value: acc.market_value,
          gain_loss: gain,
          gain_pct: acc.book_value ? (gain / acc.book_value) * 100 : 0,
          currency: acc.currency,
        };
      });
    }

    // Weight calculated within each currency bucket of the filtered set
    const ccyTotals = {};
    for (const r of list) {
      ccyTotals[r.currency] = (ccyTotals[r.currency] || 0) + Math.max(0, r.market_value);
    }
    const withWeight = list.map((r) => ({
      ...r,
      weight_pct: ccyTotals[r.currency] > 0 ? (Math.max(0, r.market_value) / ccyTotals[r.currency]) * 100 : 0,
    }));

    const factor = sort.dir === 'asc' ? 1 : -1;
    const textCols = new Set(['ticker', 'asset_name', 'account_name', 'currency']);
    return withWeight.sort((a, b) => {
      if (textCols.has(sort.by)) {
        return factor * collator.compare(a[sort.by] || '', b[sort.by] || '');
      }
      return factor * ((Number(a[sort.by]) || 0) - (Number(b[sort.by]) || 0));
    });
  }, [filteredLines, groupByTicker, sort]);

  // Compute filtered subtotals per currency + gainers/losers
  const filteredStats = useMemo(() => {
    const byCcy = {};
    let gainers = 0;
    let losers = 0;
    for (const r of displayRows) {
      const bucket = (byCcy[r.currency] ||= { count: 0, book: 0, market: 0 });
      bucket.count += 1;
      bucket.book += r.book_value;
      bucket.market += r.market_value;
      if (r.gain_loss > 0.005) gainers += 1;
      else if (r.gain_loss < -0.005) losers += 1;
    }
    const entries = Object.entries(byCcy)
      .map(([ccy, b]) => {
        const gain = b.market - b.book;
        return { ccy, ...b, gain, gainPct: b.book ? (gain / b.book) * 100 : 0 };
      })
      .sort((a, b) => b.market - a.market);
    return { entries, gainers, losers };
  }, [displayRows]);

  const toggleSort = (col) => {
    setSort((curr) => (curr.by === col && curr.dir === 'desc' ? { by: col, dir: 'asc' } : { by: col, dir: 'desc' }));
  };

  if (holdingsLoading && !holdings) return <div className="loading label">Loading…</div>;
  if (!holdings || !rawItems.length) return <EmptyState />;

  const { as_of: serverAsOf, by_currency: serverByCurrency } = holdings;
  const activeAsOf = asOf || serverAsOf || '';
  const idx = dates.findIndex((d) => d.date === activeAsOf);
  const prev = idx >= 0 && idx < dates.length - 1 ? dates[idx + 1] : null;
  const next = idx > 0 ? dates[idx - 1] : null;

  const cadBucket = serverByCurrency?.CAD;
  const usdBucket = serverByCurrency?.USD;
  const primaryBucket = filteredStats.entries[0];
  const singleCcy = filteredStats.entries.length === 1 ? filteredStats.entries[0] : null;

  return (
    <>
      {/* Compact Currency-Accurate KPI Row */}
      <div className="kpi-row" style={{ marginBottom: 'var(--sp-4)' }}>
        {cadBucket && (
          <div className="kpi">
            <div className="l">CAD Holdings · {cadBucket.count} lines</div>
            <div className="v">{formatMoney(cadBucket.market_value, 'CAD', hideBalances)}</div>
            <div className="d">
              Book {formatMoney(cadBucket.book_value, 'CAD', hideBalances)} ·{' '}
              <span className={cadBucket.gain_loss >= 0 ? 'pos' : 'neg'}>
                {cadBucket.gain_loss >= 0 ? '+' : '−'}{formatMoney(Math.abs(cadBucket.gain_loss), 'CAD', hideBalances)} ({cadBucket.gain_pct.toFixed(1)}%)
              </span>
            </div>
          </div>
        )}
        {usdBucket && (
          <div className="kpi">
            <div className="l">USD Holdings · {usdBucket.count} lines</div>
            <div className="v">{formatMoney(usdBucket.market_value, 'USD', hideBalances)}</div>
            <div className="d">
              Book {formatMoney(usdBucket.book_value, 'USD', hideBalances)} ·{' '}
              <span className={usdBucket.gain_loss >= 0 ? 'pos' : 'neg'}>
                {usdBucket.gain_loss >= 0 ? '+' : '−'}{formatMoney(Math.abs(usdBucket.gain_loss), 'USD', hideBalances)} ({usdBucket.gain_pct.toFixed(1)}%)
              </span>
            </div>
          </div>
        )}
        <div className="kpi">
          <div className="l">Visible Positions</div>
          <div className="v">{displayRows.length}</div>
          <div className="d">
            <span className="pos">{filteredStats.gainers} up</span> ·{' '}
            <span className="neg">{filteredStats.losers} down</span> ·{' '}
            {groupByTicker ? 'grouped' : 'per-account'}
          </div>
        </div>
        <div className="kpi">
          <div className="l">Snapshot</div>
          <div className="v" style={{ fontSize: 17 }}>{activeAsOf || '—'}</div>
          <div className="d">
            {dates.length} {dates.length === 1 ? 'snapshot' : 'snapshots'} · {snapshotAccounts.length} accts
          </div>
        </div>
      </div>

      {/* Unified Dense Toolbar */}
      <div className="ledger-controls">
        <div className="ledger-controls-row">
          <AccountPicker
            accounts={snapshotAccounts}
            value={accountId}
            mode="holdings"
            hideBalances={hideBalances}
            onChange={({ accountId: nextId }) => setAccountId(nextId)}
          />

          <div className="search-box">
            <Search size={12} aria-hidden="true" />
            <input
              type="search"
              placeholder="Filter ticker, name, account…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              aria-label="Search holdings"
            />
            {search && (
              <button type="button" className="search-box-clear" onClick={() => setSearch('')} aria-label="Clear search">
                <X size={11} />
              </button>
            )}
          </div>

          {currencies.length > 1 && (
            <div className="seg-group" role="group" aria-label="Currency filter">
              <button type="button" className={currencyFilter === 'ALL' ? 'active' : ''} onClick={() => setCurrencyFilter('ALL')}>All</button>
              {currencies.map((ccy) => (
                <button key={ccy} type="button" className={currencyFilter === ccy ? 'active' : ''} onClick={() => setCurrencyFilter(ccy)}>
                  {ccy}
                </button>
              ))}
            </div>
          )}

          <div className="seg-group" role="group" aria-label="Grouping mode">
            <button type="button" className={!groupByTicker ? 'active' : ''} onClick={() => setGroupByTicker(false)}>By Line</button>
            <button type="button" className={groupByTicker ? 'active' : ''} onClick={() => setGroupByTicker(true)}>By Ticker</button>
          </div>

          <div className="toolbar-spacer" />

          {dates.length > 0 && (
            <div className="flex items-center gap-1" style={{ gap: 4 }}>
              <button
                type="button"
                className="btn btn-sm btn-ghost"
                onClick={() => prev && setAsOf(prev.date)}
                disabled={!prev}
                title="Older snapshot"
                aria-label="Older snapshot"
              >
                ←
              </button>
              <select
                value={activeAsOf}
                onChange={(e) => setAsOf(e.target.value)}
                aria-label="Holdings snapshot date"
                style={{ width: 185 }}
              >
                {dates.map((d) => (
                  <option key={d.date} value={d.date}>
                    {formatDateFull(d.date)} · {d.count}
                  </option>
                ))}
              </select>
              <button
                type="button"
                className="btn btn-sm btn-ghost"
                onClick={() => next && setAsOf(next.date)}
                disabled={!next}
                title="Newer snapshot"
                aria-label="Newer snapshot"
              >
                →
              </button>
              {dates.length > 1 && activeAsOf !== dates[0].date && (
                <button type="button" className="btn btn-sm btn-ghost" onClick={() => setAsOf(dates[0].date)}>
                  Latest
                </button>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Filtered Currency Summary Strip */}
      {filteredStats.entries.length > 0 && (
        <div className="summary-strip">
          <div className="summary-metrics">
            {filteredStats.entries.map((b) => (
              <span key={b.ccy} className="summary-metric">
                <span className="pill pill-meta">{b.ccy}</span>
                <span>{formatMoney(b.market, b.ccy, hideBalances)}</span>
                <span className="c">book {formatMoney(b.book, b.ccy, hideBalances)}</span>
                <span className={b.gain >= 0 ? 'pos' : 'neg'}>
                  {b.gain >= 0 ? '+' : '−'}{formatMoney(Math.abs(b.gain), b.ccy, hideBalances)} ({b.gainPct >= 0 ? '+' : ''}{b.gainPct.toFixed(1)}%)
                </span>
                <span className="c">· {b.count} pos</span>
              </span>
            ))}
          </div>
          {(accountId || search || currencyFilter !== 'ALL') && (
            <button
              type="button"
              className="flow-pill"
              onClick={() => { setAccountId(''); setSearch(''); setCurrencyFilter('ALL'); }}
            >
              <X size={10} /> Clear filters
            </button>
          )}
        </div>
      )}

      {/* Dense Sortable Positions Table */}
      <div className="table-wrap table-scroll" tabIndex={0} role="region" aria-label="Portfolio holdings">
        <table className="dense">
          <thead>
            <tr>
              <SortTh column="ticker" sort={sort} onSort={toggleSort} style={{ width: 82 }}>Ticker</SortTh>
              <SortTh column="asset_name" sort={sort} onSort={toggleSort}>Asset Name</SortTh>
              <SortTh column="account_name" sort={sort} onSort={toggleSort} style={{ width: 175 }}>Account</SortTh>
              <SortTh column="quantity" sort={sort} onSort={toggleSort} align="right" style={{ width: 82 }}>Qty</SortTh>
              <SortTh column="avg_cost" sort={sort} onSort={toggleSort} align="right" style={{ width: 88 }}>Avg Cost</SortTh>
              <SortTh column="unit_price" sort={sort} onSort={toggleSort} align="right" style={{ width: 88 }}>Price</SortTh>
              <SortTh column="book_value" sort={sort} onSort={toggleSort} align="right" style={{ width: 108 }}>Book</SortTh>
              <SortTh column="market_value" sort={sort} onSort={toggleSort} align="right" style={{ width: 108 }}>Market</SortTh>
              <SortTh column="gain_loss" sort={sort} onSort={toggleSort} align="right" style={{ width: 102 }}>P/L ($)</SortTh>
              <SortTh column="gain_pct" sort={sort} onSort={toggleSort} align="right" style={{ width: 70 }}>P/L %</SortTh>
              <SortTh column="weight_pct" sort={sort} onSort={toggleSort} align="right" style={{ width: 96 }}>Weight</SortTh>
              <SortTh column="currency" sort={sort} onSort={toggleSort} style={{ width: 44 }}>Ccy</SortTh>
            </tr>
          </thead>
          <tbody>
            {displayRows.map((h) => {
              const acctParsed = parseAccountLabel(h.account_name);
              const acctType = h.account_type ? formatAccountType(h.account_type) : null;
              return (
                <tr key={h.key}>
                  <td className="num"><strong>{h.ticker}</strong></td>
                  <td style={{ maxWidth: 240 }}>
                    <span className="truncate muted" title={h.asset_name}>{h.asset_name || '—'}</span>
                  </td>
                  <td style={{ maxWidth: 175 }}>
                    <div className="ledger-acct-cell">
                      {acctType && <span className="pill pill-type">{acctType.short}</span>}
                      {h.account_id ? (
                        <button
                          type="button"
                          className="cell-link truncate muted"
                          title={`${h.account_name} (click to view account ledger)`}
                          onClick={() => jumpToLedger({ accountId: String(h.account_id), days: 365, periodKey: '365' })}
                        >
                          {acctParsed.label}
                        </button>
                      ) : (
                        <span className="muted truncate" title={h.account_names_title || h.account_name}>
                          {h.account_name || '—'}
                        </span>
                      )}
                    </div>
                  </td>
                  <td className="num r">{formatQuantity(h.quantity)}</td>
                  <td className="num r muted">{formatMoney(h.avg_cost, h.currency, hideBalances)}</td>
                  <td className="num r">{formatMoney(h.unit_price, h.currency, hideBalances)}</td>
                  <td className="num r muted">{formatMoney(h.book_value, h.currency, hideBalances)}</td>
                  <td className="num r"><strong>{formatMoney(h.market_value, h.currency, hideBalances)}</strong></td>
                  <td className={cn('num r', h.gain_loss >= 0 ? 'pos' : 'neg')}>
                    {h.gain_loss >= 0 ? '+' : '−'}{formatMoney(Math.abs(h.gain_loss), h.currency, hideBalances)}
                  </td>
                  <td className={cn('num r', h.gain_pct >= 0 ? 'pos' : 'neg')}>
                    {h.gain_pct >= 0 ? '+' : ''}{h.gain_pct.toFixed(1)}%
                  </td>
                  <td className="num r muted">
                    {h.weight_pct.toFixed(1)}%
                    <span className="mini-bar" aria-hidden="true">
                      <span style={{ width: `${Math.min(100, h.weight_pct)}%` }} />
                    </span>
                  </td>
                  <td className="num muted">{h.currency}</td>
                </tr>
              );
            })}
          </tbody>

          {displayRows.length > 0 && (
            <tfoot>
              <tr>
                <td colSpan={6} className="muted">
                  {singleCcy
                    ? `Total (${displayRows.length} ${groupByTicker ? 'tickers' : 'positions'} · ${singleCcy.ccy})`
                    : `Showing ${displayRows.length} positions across ${filteredStats.entries.map((e) => e.ccy).join(' + ')} (filter by currency for sum)`}
                </td>
                <td className="num r muted">
                  {singleCcy ? formatMoney(singleCcy.book, singleCcy.ccy, hideBalances) : '—'}
                </td>
                <td className="num r">
                  {singleCcy ? formatMoney(singleCcy.market, singleCcy.ccy, hideBalances) : '—'}
                </td>
                <td className={cn('num r', singleCcy && (singleCcy.gain >= 0 ? 'pos' : 'neg'))}>
                  {singleCcy
                    ? `${singleCcy.gain >= 0 ? '+' : '−'}${formatMoney(Math.abs(singleCcy.gain), singleCcy.ccy, hideBalances)}`
                    : '—'}
                </td>
                <td className={cn('num r', singleCcy && (singleCcy.gainPct >= 0 ? 'pos' : 'neg'))}>
                  {singleCcy ? `${singleCcy.gainPct >= 0 ? '+' : ''}${singleCcy.gainPct.toFixed(1)}%` : '—'}
                </td>
                <td className="num r muted">{singleCcy ? '100.0%' : '—'}</td>
                <td className="num muted">{singleCcy ? singleCcy.ccy : (primaryBucket ? 'MIX' : '')}</td>
              </tr>
            </tfoot>
          )}
        </table>

        {displayRows.length === 0 && (
          <div className="label" style={{ padding: 'var(--sp-5)' }}>No positions match current filters.</div>
        )}
      </div>
    </>
  );
}

function EmptyState() {
  const { setView } = useStore();
  return (
    <div style={{ padding: 'var(--sp-8) 0', textAlign: 'center' }}>
      <div className="label mb-3">No Holdings</div>
      <h2 style={{ fontFamily: 'var(--font-mono)', fontSize: 28, fontWeight: 700, marginBottom: 'var(--sp-4)', letterSpacing: '-0.01em' }}>
        Import a Wealthsimple CSV to begin.
      </h2>
      <button type="button" className="btn btn-primary" onClick={() => setView('import')}>Import Data →</button>
    </div>
  );
}
