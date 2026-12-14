import { useEffect, useMemo, useState } from 'react';
import { ArrowRight, GitCompareArrows, Search, TrendingUp, X } from 'lucide-react';
import {
  Area,
  Bar,
  BarChart,
  Cell,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { useStore } from '../../store/ledger';
import { api } from '../../api/client';
import {
  cn,
  formatAccountType,
  formatDate,
  formatDateCompact,
  formatDateFull,
  formatMoney,
  formatQuantity,
  parseAccountLabel,
} from '../../utils/format';
import AccountPicker from '../common/AccountPicker';
import SortTh from '../common/SortTh';

const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' });

const ALLOC_PALETTE = [
  '#1D9E75',
  '#D4A43A',
  '#4E9AF1',
  '#E07B53',
  '#9B7EDE',
  '#3DB8B0',
  '#C96A8A',
  '#8FA39B',
];

const DIFF_STATUS_META = {
  added: { label: 'NEW', cls: 'pill-added' },
  removed: { label: 'EXIT', cls: 'pill-removed' },
  increased: { label: 'UP', cls: 'pill-xfer' },
  decreased: { label: 'DOWN', cls: 'pill-off' },
};

export default function Holdings() {
  const { holdings, holdingsLoading, fetchHoldings, hideBalances, jumpToLedger } = useStore();
  const [subTab, setSubTab] = useState('positions');
  const [dates, setDates] = useState([]);
  const [asOf, setAsOf] = useState('');
  const [accounts, setAccounts] = useState([]);
  const [accountId, setAccountId] = useState('');
  const [accountTypeFilter, setAccountTypeFilter] = useState('');
  const [allocMode, setAllocMode] = useState('type');
  const [currencyFilter, setCurrencyFilter] = useState('ALL');
  const [groupByTicker, setGroupByTicker] = useState(false);
  const [search, setSearch] = useState('');
  const [sort, setSort] = useState({ by: 'market_value_cad', dir: 'desc' });

  // History state
  const [historyData, setHistoryData] = useState(null);
  const [historyLoading, setHistoryLoading] = useState(false);

  // Diff state
  const [diffFrom, setDiffFrom] = useState('');
  const [diffTo, setDiffTo] = useState('');
  const [diffGroupBy, setDiffGroupBy] = useState('ticker');
  const [diffStatusFilter, setDiffStatusFilter] = useState('ALL');
  const [diffSearch, setDiffSearch] = useState('');
  const [diffSort, setDiffSort] = useState({ by: 'market_delta_cad', dir: 'desc' });
  const [diffData, setDiffData] = useState(null);
  const [diffLoading, setDiffLoading] = useState(false);

  useEffect(() => {
    api.getHoldingsDates()
      .then((d) => {
        const list = d?.dates || [];
        setDates(list);
        if (list.length > 0 && !asOf) setAsOf(list[0].date);
        if (list.length >= 2) {
          setDiffTo((prev) => prev || list[0].date);
          setDiffFrom((prev) => prev || list[1].date);
        }
      })
      .catch(() => {});
    api.getAccounts().then((d) => setAccounts(d.accounts || [])).catch(() => {});
  }, []);

  useEffect(() => {
    fetchHoldings(asOf || undefined);
  }, [asOf]);

  useEffect(() => {
    if (subTab !== 'history') return;
    setHistoryLoading(true);
    api.getHoldingsHistory(accountId || undefined)
      .then((d) => setHistoryData(d))
      .catch(() => setHistoryData(null))
      .finally(() => setHistoryLoading(false));
  }, [subTab, accountId]);

  useEffect(() => {
    if (subTab !== 'diff' || !diffFrom || !diffTo) return;
    setDiffLoading(true);
    api.getHoldingsDiff({
      from_date: diffFrom,
      to_date: diffTo,
      account_id: accountId || undefined,
      group_by: diffGroupBy,
    })
      .then((d) => setDiffData(d))
      .catch(() => setDiffData(null))
      .finally(() => setDiffLoading(false));
  }, [subTab, diffFrom, diffTo, accountId, diffGroupBy]);

  const rawItems = holdings?.holdings || [];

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
      if (accountTypeFilter && (h.account_type || 'other') !== accountTypeFilter) return false;
      const ccy = (h.currency || 'CAD').toUpperCase();
      if (currencyFilter !== 'ALL' && ccy !== currencyFilter) return false;
      if (needle) {
        const hay = `${h.ticker || ''} ${h.asset_name || ''} ${h.account_name || ''} ${h.account_type || ''}`.toLowerCase();
        if (!hay.includes(needle)) return false;
      }
      return true;
    });
  }, [rawItems, accountId, accountTypeFilter, currencyFilter, search]);

  const displayRows = useMemo(() => {
    let list;
    if (!groupByTicker) {
      list = filteredLines.map((h) => {
        const qty = Number(h.quantity) || 0;
        const book = Number(h.book_value) || 0;
        const market = Number(h.market_value) || 0;
        const bookCad = Number(h.book_value_cad ?? book) || 0;
        const marketCad = Number(h.market_value_cad ?? market) || 0;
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
          book_value_cad: bookCad,
          market_value_cad: marketCad,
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
            book_value_cad: 0,
            market_value_cad: 0,
            currency: ccy,
          };
          map.set(groupKey, acc);
        }
        if (h.account_id) acc.accountIds.add(h.account_id);
        if (h.account_name) acc.accountNames.add(parseAccountLabel(h.account_name).label);
        acc.quantity += Number(h.quantity) || 0;
        acc.book_value += Number(h.book_value) || 0;
        acc.market_value += Number(h.market_value) || 0;
        acc.book_value_cad += Number(h.book_value_cad ?? h.book_value) || 0;
        acc.market_value_cad += Number(h.market_value_cad ?? h.market_value) || 0;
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
          book_value_cad: acc.book_value_cad,
          market_value_cad: acc.market_value_cad,
          gain_loss: gain,
          gain_pct: acc.book_value ? (gain / acc.book_value) * 100 : 0,
          currency: acc.currency,
        };
      });
    }

    // Weight normalized in CAD across the filtered portfolio
    const totalMarketCad = list.reduce((s, r) => s + Math.max(0, r.market_value_cad), 0);
    const withWeight = list.map((r) => ({
      ...r,
      weight_pct: totalMarketCad > 0 ? (Math.max(0, r.market_value_cad) / totalMarketCad) * 100 : 0,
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

  const filteredStats = useMemo(() => {
    const byCcy = {};
    let gainers = 0;
    let losers = 0;
    let bookCad = 0;
    let marketCad = 0;
    for (const r of displayRows) {
      const bucket = (byCcy[r.currency] ||= { count: 0, book: 0, market: 0 });
      bucket.count += 1;
      bucket.book += r.book_value;
      bucket.market += r.market_value;
      bookCad += r.book_value_cad;
      marketCad += r.market_value_cad;
      if (r.gain_loss > 0.005) gainers += 1;
      else if (r.gain_loss < -0.005) losers += 1;
    }
    const entries = Object.entries(byCcy)
      .map(([ccy, b]) => {
        const gain = b.market - b.book;
        return { ccy, ...b, gain, gainPct: b.book ? (gain / b.book) * 100 : 0 };
      })
      .sort((a, b) => b.market - a.market);
    const gainCad = marketCad - bookCad;
    return {
      entries,
      gainers,
      losers,
      bookCad,
      marketCad,
      gainCad,
      gainPctCad: bookCad ? (gainCad / bookCad) * 100 : 0,
    };
  }, [displayRows]);

  const diffRows = useMemo(() => {
    const raw = diffData?.changes || [];
    const needle = diffSearch.trim().toLowerCase();
    const filtered = raw.filter((r) => {
      if (diffStatusFilter !== 'ALL' && r.status !== diffStatusFilter) return false;
      if (needle) {
        const hay = `${r.ticker} ${r.asset_name} ${r.account_name || ''}`.toLowerCase();
        if (!hay.includes(needle)) return false;
      }
      return true;
    });
    const factor = diffSort.dir === 'asc' ? 1 : -1;
    const textCols = new Set(['status', 'ticker', 'asset_name', 'account_name', 'currency']);
    return [...filtered].sort((a, b) => {
      if (textCols.has(diffSort.by)) {
        return factor * collator.compare(a[diffSort.by] || '', b[diffSort.by] || '');
      }
      if (diffSort.by === 'market_delta_cad') {
        return factor * ((Number(a.market_delta_cad) || 0) - (Number(b.market_delta_cad) || 0));
      }
      return factor * ((Number(a[diffSort.by]) || 0) - (Number(b[diffSort.by]) || 0));
    });
  }, [diffData, diffStatusFilter, diffSearch, diffSort]);

  const toggleSort = (col) => {
    setSort((curr) => (curr.by === col && curr.dir === 'desc' ? { by: col, dir: 'asc' } : { by: col, dir: 'desc' }));
  };

  const toggleDiffSort = (col) => {
    setDiffSort((curr) => (curr.by === col && curr.dir === 'desc' ? { by: col, dir: 'asc' } : { by: col, dir: 'desc' }));
  };

  if (holdingsLoading && !holdings) return <div className="loading label">Loading…</div>;
  if (!holdings || !rawItems.length) return <EmptyState />;

  const { as_of: serverAsOf, by_currency: serverByCurrency, cad_equivalent: cadEq, fx, by_account_type: byType, by_account: byAcct } = holdings;
  const activeAsOf = asOf || serverAsOf || '';
  const idx = dates.findIndex((d) => d.date === activeAsOf);
  const prev = idx >= 0 && idx < dates.length - 1 ? dates[idx + 1] : null;
  const next = idx > 0 ? dates[idx - 1] : null;

  const cadBucket = serverByCurrency?.CAD;
  const usdBucket = serverByCurrency?.USD;
  const usdFx = fx?.USD_CAD;
  const singleCcy = filteredStats.entries.length === 1 ? filteredStats.entries[0] : null;
  const allocList = allocMode === 'type' ? (byType || []) : (byAcct || []);

  const openDiffFor = (fromDt, toDt) => {
    setDiffFrom(fromDt);
    setDiffTo(toDt);
    setSubTab('diff');
  };

  return (
    <>
      {/* Currency-Accurate CAD-Equivalent + Native KPI Row */}
      <div className="kpi-row" style={{ marginBottom: 'var(--sp-3)' }}>
        <div className="kpi">
          <div className="l">
            Portfolio (CAD Eq.)
            {usdFx && (
              <span className="dim" style={{ marginLeft: 6, letterSpacing: '0.06em' }} title={`FX rate from ${usdFx.source} (${usdFx.rate_date || 'latest'})`}>
                · USD {usdFx.rate.toFixed(4)}
              </span>
            )}
          </div>
          <div className="v">{formatMoney(cadEq?.market_value ?? holdings.total_market_value, 'CAD', hideBalances)}</div>
          <div className="d">
            Book {formatMoney(cadEq?.book_value ?? holdings.total_book_value, 'CAD', hideBalances)} ·{' '}
            <span className={(cadEq?.gain_loss ?? 0) >= 0 ? 'pos' : 'neg'}>
              {(cadEq?.gain_loss ?? 0) >= 0 ? '+' : '−'}{formatMoney(Math.abs(cadEq?.gain_loss ?? 0), 'CAD', hideBalances)} ({(cadEq?.gain_pct ?? 0).toFixed(1)}%)
            </span>
          </div>
        </div>

        {cadBucket && (
          <div className="kpi">
            <div className="l">CAD Native · {cadBucket.count} lines</div>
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
            <div className="l">USD Native · {usdBucket.count} lines</div>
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
          <div className="l">Snapshot · {activeAsOf || '—'}</div>
          <div className="v">{rawItems.length} <span className="muted" style={{ fontSize: 12, fontWeight: 400 }}>lines</span></div>
          <div className="d">
            <span className="pos">{filteredStats.gainers} up</span> ·{' '}
            <span className="neg">{filteredStats.losers} down</span> · {dates.length} snaps
          </div>
        </div>
      </div>

      {/* Sub-navigation Tabs */}
      <div className="tabs" style={{ marginBottom: 'var(--sp-3)' }}>
        <button type="button" className={cn('tab', subTab === 'positions' && 'active')} onClick={() => setSubTab('positions')}>
          Positions ({rawItems.length})
        </button>
        <button type="button" className={cn('tab', subTab === 'history' && 'active')} onClick={() => setSubTab('history')}>
          <TrendingUp size={12} style={{ marginRight: 5, verticalAlign: '-1px' }} />
          History ({dates.length})
        </button>
        {dates.length >= 2 && (
          <button type="button" className={cn('tab', subTab === 'diff' && 'active')} onClick={() => setSubTab('diff')}>
            <GitCompareArrows size={12} style={{ marginRight: 5, verticalAlign: '-1px' }} />
            Snapshot Diff
          </button>
        )}
      </div>

      {/* ─── TAB 1: POSITIONS ─────────────────────────────────────── */}
      {subTab === 'positions' && (
        <>
          {/* Allocation Strip */}
          {allocList.length > 0 && (
            <div className="alloc-strip">
              <div className="alloc-head">
                <span className="label">Allocation (CAD Eq.)</span>
                <div className="flex items-center gap-2">
                  {(accountTypeFilter || accountId) && (
                    <button
                      type="button"
                      className="flow-pill"
                      onClick={() => { setAccountTypeFilter(''); setAccountId(''); }}
                    >
                      <X size={10} /> Clear slice
                    </button>
                  )}
                  <div className="seg-group" role="group" aria-label="Allocation grouping">
                    <button type="button" className={allocMode === 'type' ? 'active' : ''} onClick={() => setAllocMode('type')}>By Type</button>
                    <button type="button" className={allocMode === 'account' ? 'active' : ''} onClick={() => setAllocMode('account')}>By Account</button>
                  </div>
                </div>
              </div>

              <div className="alloc-bar">
                {allocList.map((row, i) => {
                  const color = ALLOC_PALETTE[i % ALLOC_PALETTE.length];
                  const label = allocMode === 'type'
                    ? formatAccountType(row.account_type).label
                    : parseAccountLabel(row.account_name).label;
                  const onClick = () => {
                    if (allocMode === 'type') {
                      setAccountTypeFilter((prevType) => (prevType === row.account_type ? '' : row.account_type));
                      setAccountId('');
                    } else if (row.account_id) {
                      setAccountId((prevId) => (String(prevId) === String(row.account_id) ? '' : String(row.account_id)));
                      setAccountTypeFilter('');
                    }
                  };
                  return (
                    <div
                      key={allocMode === 'type' ? row.account_type : row.account_id}
                      className="alloc-seg"
                      style={{ width: `${Math.max(row.share_pct, 0.4)}%`, background: color }}
                      title={`${label}: ${formatMoney(row.market_value_cad, 'CAD', hideBalances)} (${row.share_pct}%) — click to filter`}
                      onClick={onClick}
                    />
                  );
                })}
              </div>

              <div className="alloc-legend">
                {allocList.map((row, i) => {
                  const color = ALLOC_PALETTE[i % ALLOC_PALETTE.length];
                  const label = allocMode === 'type'
                    ? formatAccountType(row.account_type).label
                    : parseAccountLabel(row.account_name).label;
                  const isActive = allocMode === 'type'
                    ? accountTypeFilter === row.account_type
                    : String(accountId) === String(row.account_id);
                  return (
                    <button
                      key={allocMode === 'type' ? row.account_type : row.account_id}
                      type="button"
                      className={cn('alloc-item', isActive && 'active')}
                      onClick={() => {
                        if (allocMode === 'type') {
                          setAccountTypeFilter(isActive ? '' : row.account_type);
                          setAccountId('');
                        } else if (row.account_id) {
                          setAccountId(isActive ? '' : String(row.account_id));
                          setAccountTypeFilter('');
                        }
                      }}
                    >
                      <span className="alloc-swatch" style={{ background: color }} />
                      <span>{label}</span>
                      <span className="num">{row.share_pct}%</span>
                      <span className="dim num">{formatMoney(row.market_value_cad, 'CAD', hideBalances)}</span>
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          {/* Unified Dense Toolbar */}
          <div className="ledger-controls">
            <div className="ledger-controls-row">
              <AccountPicker
                accounts={snapshotAccounts}
                value={accountId}
                mode="holdings"
                hideBalances={hideBalances}
                onChange={({ accountId: nextId }) => { setAccountId(nextId); setAccountTypeFilter(''); }}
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
                <div className="flex items-center" style={{ gap: 4 }}>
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

          {/* Filtered Summary Strip */}
          {filteredStats.entries.length > 0 && (
            <div className="summary-strip">
              <div className="summary-metrics">
                {filteredStats.entries.length > 1 && (
                  <span className="summary-metric">
                    <span className="k">CAD Eq</span>
                    <span>{formatMoney(filteredStats.marketCad, 'CAD', hideBalances)}</span>
                    <span className={filteredStats.gainCad >= 0 ? 'pos' : 'neg'}>
                      ({filteredStats.gainPctCad >= 0 ? '+' : ''}{filteredStats.gainPctCad.toFixed(1)}%)
                    </span>
                  </span>
                )}
                {filteredStats.entries.map((b) => (
                  <span key={b.ccy} className="summary-metric">
                    <span className="pill pill-meta">{b.ccy}</span>
                    <span>{formatMoney(b.market, b.ccy, hideBalances)}</span>
                    <span className="c">book {formatMoney(b.book, b.ccy, hideBalances)}</span>
                    <span className={b.gain >= 0 ? 'pos' : 'neg'}>
                      {b.gain >= 0 ? '+' : '−'}{formatMoney(Math.abs(b.gain), b.ccy, hideBalances)} ({b.gainPct >= 0 ? '+' : ''}{b.gainPct.toFixed(1)}%)
                    </span>
                    <span className="c">· {b.count}</span>
                  </span>
                ))}
              </div>
              {(accountId || accountTypeFilter || search || currencyFilter !== 'ALL') && (
                <button
                  type="button"
                  className="flow-pill"
                  onClick={() => { setAccountId(''); setAccountTypeFilter(''); setSearch(''); setCurrencyFilter('ALL'); }}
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
                  <SortTh column="quantity" sort={sort} onSort={toggleSort} align="right" style={{ width: 80 }}>Qty</SortTh>
                  <SortTh column="avg_cost" sort={sort} onSort={toggleSort} align="right" style={{ width: 86 }}>Avg Cost</SortTh>
                  <SortTh column="unit_price" sort={sort} onSort={toggleSort} align="right" style={{ width: 86 }}>Price</SortTh>
                  <SortTh column="book_value" sort={sort} onSort={toggleSort} align="right" style={{ width: 106 }}>Book</SortTh>
                  <SortTh column="market_value_cad" sort={sort} onSort={toggleSort} align="right" style={{ width: 108 }}>Market</SortTh>
                  <SortTh column="gain_loss" sort={sort} onSort={toggleSort} align="right" style={{ width: 100 }}>P/L ($)</SortTh>
                  <SortTh column="gain_pct" sort={sort} onSort={toggleSort} align="right" style={{ width: 68 }}>P/L %</SortTh>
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
                              title={`${h.account_name} (click to open account ledger)`}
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
                      <td className="num r" title={h.currency !== 'CAD' ? `≈ ${formatMoney(h.market_value_cad, 'CAD', hideBalances)} CAD` : undefined}>
                        <strong>{formatMoney(h.market_value, h.currency, hideBalances)}</strong>
                      </td>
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
                        : `Total CAD Eq. (${displayRows.length} ${groupByTicker ? 'tickers' : 'positions'} · CAD + USD converted)`}
                    </td>
                    <td className="num r muted">
                      {singleCcy
                        ? formatMoney(singleCcy.book, singleCcy.ccy, hideBalances)
                        : formatMoney(filteredStats.bookCad, 'CAD', hideBalances)}
                    </td>
                    <td className="num r">
                      {singleCcy
                        ? formatMoney(singleCcy.market, singleCcy.ccy, hideBalances)
                        : formatMoney(filteredStats.marketCad, 'CAD', hideBalances)}
                    </td>
                    <td className={cn('num r', (singleCcy ? singleCcy.gain : filteredStats.gainCad) >= 0 ? 'pos' : 'neg')}>
                      {(() => {
                        const g = singleCcy ? singleCcy.gain : filteredStats.gainCad;
                        const c = singleCcy ? singleCcy.ccy : 'CAD';
                        return `${g >= 0 ? '+' : '−'}${formatMoney(Math.abs(g), c, hideBalances)}`;
                      })()}
                    </td>
                    <td className={cn('num r', (singleCcy ? singleCcy.gainPct : filteredStats.gainPctCad) >= 0 ? 'pos' : 'neg')}>
                      {(() => {
                        const p = singleCcy ? singleCcy.gainPct : filteredStats.gainPctCad;
                        return `${p >= 0 ? '+' : ''}${p.toFixed(1)}%`;
                      })()}
                    </td>
                    <td className="num r muted">100.0%</td>
                    <td className="num muted">{singleCcy ? singleCcy.ccy : 'CAD*'}</td>
                  </tr>
                </tfoot>
              )}
            </table>

            {displayRows.length === 0 && (
              <div className="label" style={{ padding: 'var(--sp-5)' }}>No positions match current filters.</div>
            )}
          </div>
        </>
      )}

      {/* ─── TAB 2: PORTFOLIO HISTORY ─────────────────────────────── */}
      {subTab === 'history' && (
        <HistoryTab
          historyData={historyData}
          loading={historyLoading}
          accounts={snapshotAccounts}
          accountId={accountId}
          onAccountChange={(nextId) => setAccountId(nextId)}
          hideBalances={hideBalances}
          onSelectSnapshot={(dt) => { setAsOf(dt); setSubTab('positions'); }}
          onCompareSnapshots={openDiffFor}
        />
      )}

      {/* ─── TAB 3: SNAPSHOT DIFF ─────────────────────────────────── */}
      {subTab === 'diff' && (
        <DiffTab
          dates={dates}
          fromDate={diffFrom}
          toDate={diffTo}
          setFromDate={setDiffFrom}
          setToDate={setDiffTo}
          groupBy={diffGroupBy}
          setGroupBy={setDiffGroupBy}
          statusFilter={diffStatusFilter}
          setStatusFilter={setDiffStatusFilter}
          search={diffSearch}
          setSearch={setDiffSearch}
          sort={diffSort}
          onSort={toggleDiffSort}
          accounts={snapshotAccounts}
          accountId={accountId}
          onAccountChange={(nextId) => setAccountId(nextId)}
          diffData={diffData}
          rows={diffRows}
          loading={diffLoading}
          hideBalances={hideBalances}
        />
      )}
    </>
  );
}

function HistoryTab({
  historyData,
  loading,
  accounts,
  accountId,
  onAccountChange,
  hideBalances,
  onSelectSnapshot,
  onCompareSnapshots,
}) {
  const series = historyData?.series || [];
  const summary = historyData?.summary;

  const chartData = useMemo(() => (
    series.map((pt, i) => {
      const prev = i > 0 ? series[i - 1] : null;
      const delta = prev ? pt.market_value_cad - prev.market_value_cad : null;
      return {
        ...pt,
        label: formatDate(pt.date),
        delta_prev: delta,
      };
    })
  ), [series]);

  return (
    <>
      <div className="ledger-controls">
        <div className="ledger-controls-row">
          <AccountPicker
            accounts={accounts}
            value={accountId}
            mode="holdings"
            hideBalances={hideBalances}
            onChange={({ accountId: nextId }) => onAccountChange(nextId)}
          />
          {summary && (
            <div className="summary-metrics" style={{ marginLeft: 8, fontFamily: 'var(--font-mono)', fontSize: 11 }}>
              <span className="summary-metric">
                <span className="k">Span</span>
                <span>{summary.start_date} → {summary.end_date}</span>
              </span>
              <span className="summary-metric">
                <span className="k">Market Δ</span>
                <span className={summary.market_delta_cad >= 0 ? 'pos' : 'neg'}>
                  {summary.market_delta_cad >= 0 ? '+' : '−'}{formatMoney(Math.abs(summary.market_delta_cad), 'CAD', hideBalances)} ({summary.market_delta_pct >= 0 ? '+' : ''}{summary.market_delta_pct.toFixed(1)}%)
                </span>
              </span>
              <span className="summary-metric">
                <span className="k">Book Δ</span>
                <span className="muted">
                  {summary.book_delta_cad >= 0 ? '+' : '−'}{formatMoney(Math.abs(summary.book_delta_cad), 'CAD', hideBalances)}
                </span>
              </span>
            </div>
          )}
        </div>
      </div>

      {loading && !series.length ? (
        <div className="loading label" style={{ padding: 'var(--sp-4)' }}>Loading history…</div>
      ) : series.length === 0 ? (
        <div className="label" style={{ padding: 'var(--sp-5)' }}>No historical snapshots for this selection.</div>
      ) : (
        <>
          <div className="grid-2 mb-4">
            <div>
              <div className="block-title">Market Value vs Book Cost (CAD Eq.)</div>
              <ResponsiveContainer width="100%" height={220}>
                <ComposedChart data={chartData} margin={{ top: 8, right: 8, bottom: 0, left: 4 }}>
                  <XAxis dataKey="label" tick={{ fontSize: 10 }} axisLine={{ stroke: 'var(--rule-2)' }} tickLine={false} />
                  <YAxis
                    tick={{ fontSize: 10 }}
                    axisLine={false}
                    tickLine={false}
                    width={68}
                    tickFormatter={(v) => (hideBalances ? '•••' : `$${(v / 1000).toFixed(0)}k`)}
                  />
                  <Tooltip
                    formatter={(v, name) => [
                      formatMoney(v, 'CAD', hideBalances),
                      name === 'market_value_cad' ? 'Market (CAD Eq.)' : 'Book Cost (CAD Eq.)',
                    ]}
                    labelFormatter={(_, payload) => payload?.[0]?.payload?.date || ''}
                  />
                  <Area
                    type="monotone"
                    dataKey="market_value_cad"
                    stroke="var(--accent)"
                    fill="var(--accent-tint)"
                    strokeWidth={2}
                    animationDuration={200}
                  />
                  <Line
                    type="monotone"
                    dataKey="book_value_cad"
                    stroke="var(--brass)"
                    strokeWidth={1.5}
                    strokeDasharray="4 3"
                    dot={false}
                    animationDuration={200}
                  />
                </ComposedChart>
              </ResponsiveContainer>
            </div>

            <div>
              <div className="block-title">Unrealized P/L Across Snapshots (CAD Eq.)</div>
              <ResponsiveContainer width="100%" height={220}>
                <BarChart data={chartData} margin={{ top: 8, right: 8, bottom: 0, left: 4 }}>
                  <XAxis dataKey="label" tick={{ fontSize: 10 }} axisLine={{ stroke: 'var(--rule-2)' }} tickLine={false} />
                  <YAxis
                    tick={{ fontSize: 10 }}
                    axisLine={false}
                    tickLine={false}
                    width={64}
                    tickFormatter={(v) => (hideBalances ? '•••' : `$${(v / 1000).toFixed(1)}k`)}
                  />
                  <Tooltip
                    formatter={(v) => [formatMoney(v, 'CAD', hideBalances), 'Unrealized P/L (CAD Eq.)']}
                    labelFormatter={(_, payload) => payload?.[0]?.payload?.date || ''}
                  />
                  <Bar dataKey="gain_loss_cad" animationDuration={200}>
                    {chartData.map((pt) => (
                      <Cell key={pt.date} fill={pt.gain_loss_cad >= 0 ? 'var(--pos)' : 'var(--neg)'} />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>

          <div className="table-wrap table-scroll" tabIndex={0} role="region" aria-label="Holdings snapshot timeline">
            <table className="dense">
              <thead>
                <tr>
                  <th scope="col" style={{ width: 96 }}>Snapshot</th>
                  <th scope="col" className="r" style={{ width: 58 }}>Lines</th>
                  <th scope="col" className="r" style={{ width: 54 }}>Accts</th>
                  <th scope="col" className="r" style={{ width: 112 }}>CAD Market</th>
                  <th scope="col" className="r" style={{ width: 112 }}>USD Market</th>
                  <th scope="col" className="r" style={{ width: 116 }}>Book (CAD Eq.)</th>
                  <th scope="col" className="r" style={{ width: 118 }}>Market (CAD Eq.)</th>
                  <th scope="col" className="r" style={{ width: 104 }}>P/L (CAD)</th>
                  <th scope="col" className="r" style={{ width: 68 }}>P/L %</th>
                  <th scope="col" className="r" style={{ width: 110 }}>Δ vs Prev</th>
                  <th scope="col" className="r" style={{ width: 78 }}>Compare</th>
                </tr>
              </thead>
              <tbody>
                {[...chartData].reverse().map((pt, revIdx, arr) => {
                  const older = arr[revIdx + 1];
                  const cadMkt = pt.by_currency?.CAD?.market_value;
                  const usdMkt = pt.by_currency?.USD?.market_value;
                  return (
                    <tr key={pt.date}>
                      <td className="num">
                        <button
                          type="button"
                          className="cell-link"
                          style={{ fontWeight: 600 }}
                          onClick={() => onSelectSnapshot(pt.date)}
                          title="Open this snapshot in Positions"
                        >
                          {formatDateCompact(pt.date)}
                        </button>
                      </td>
                      <td className="num r muted">{pt.positions}</td>
                      <td className="num r muted">{pt.accounts}</td>
                      <td className="num r muted">{cadMkt !== undefined ? formatMoney(cadMkt, 'CAD', hideBalances) : '—'}</td>
                      <td className="num r muted">{usdMkt !== undefined ? formatMoney(usdMkt, 'USD', hideBalances) : '—'}</td>
                      <td className="num r muted">{formatMoney(pt.book_value_cad, 'CAD', hideBalances)}</td>
                      <td className="num r"><strong>{formatMoney(pt.market_value_cad, 'CAD', hideBalances)}</strong></td>
                      <td className={cn('num r', pt.gain_loss_cad >= 0 ? 'pos' : 'neg')}>
                        {pt.gain_loss_cad >= 0 ? '+' : '−'}{formatMoney(Math.abs(pt.gain_loss_cad), 'CAD', hideBalances)}
                      </td>
                      <td className={cn('num r', pt.gain_pct >= 0 ? 'pos' : 'neg')}>
                        {pt.gain_pct >= 0 ? '+' : ''}{pt.gain_pct.toFixed(1)}%
                      </td>
                      <td className={cn('num r', pt.delta_prev === null ? 'dim' : (pt.delta_prev >= 0 ? 'pos' : 'neg'))}>
                        {pt.delta_prev === null
                          ? '—'
                          : `${pt.delta_prev >= 0 ? '+' : '−'}${formatMoney(Math.abs(pt.delta_prev), 'CAD', hideBalances)}`}
                      </td>
                      <td className="r">
                        {older && (
                          <button
                            type="button"
                            className="btn btn-sm btn-ghost"
                            style={{ padding: '1px 6px', fontSize: 9.5 }}
                            onClick={() => onCompareSnapshots(older.date, pt.date)}
                            title={`Diff ${older.date} → ${pt.date}`}
                          >
                            Diff →
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </>
      )}
    </>
  );
}

function DiffTab({
  dates,
  fromDate,
  toDate,
  setFromDate,
  setToDate,
  groupBy,
  setGroupBy,
  statusFilter,
  setStatusFilter,
  search,
  setSearch,
  sort,
  onSort,
  accounts,
  accountId,
  onAccountChange,
  diffData,
  rows,
  loading,
  hideBalances,
}) {
  const s = diffData?.summary;

  return (
    <>
      <div className="ledger-controls">
        <div className="ledger-controls-row">
          <select value={fromDate} onChange={(e) => setFromDate(e.target.value)} aria-label="Baseline snapshot" style={{ width: 170 }}>
            {dates.map((d) => (
              <option key={d.date} value={d.date}>From {formatDateCompact(d.date)} ({d.count})</option>
            ))}
          </select>
          <ArrowRight size={13} className="muted" aria-hidden="true" />
          <select value={toDate} onChange={(e) => setToDate(e.target.value)} aria-label="Target snapshot" style={{ width: 170 }}>
            {dates.map((d) => (
              <option key={d.date} value={d.date}>To {formatDateCompact(d.date)} ({d.count})</option>
            ))}
          </select>

          {dates.length >= 2 && (
            <div className="seg-group" role="group" aria-label="Quick diff ranges">
              <button
                type="button"
                className={fromDate === dates[1].date && toDate === dates[0].date ? 'active' : ''}
                onClick={() => { setFromDate(dates[1].date); setToDate(dates[0].date); }}
              >
                Prev → Latest
              </button>
              <button
                type="button"
                className={fromDate === dates[dates.length - 1].date && toDate === dates[0].date ? 'active' : ''}
                onClick={() => { setFromDate(dates[dates.length - 1].date); setToDate(dates[0].date); }}
              >
                First → Latest
              </button>
            </div>
          )}

          <AccountPicker
            accounts={accounts}
            value={accountId}
            mode="holdings"
            hideBalances={hideBalances}
            onChange={({ accountId: nextId }) => onAccountChange(nextId)}
          />

          <div className="seg-group" role="group" aria-label="Diff grouping">
            <button type="button" className={groupBy === 'ticker' ? 'active' : ''} onClick={() => setGroupBy('ticker')}>By Ticker</button>
            <button type="button" className={groupBy === 'account_ticker' ? 'active' : ''} onClick={() => setGroupBy('account_ticker')}>By Account</button>
          </div>

          <div className="search-box">
            <Search size={12} aria-hidden="true" />
            <input
              type="search"
              placeholder="Filter ticker or name…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              aria-label="Filter diff"
            />
            {search && (
              <button type="button" className="search-box-clear" onClick={() => setSearch('')} aria-label="Clear search">
                <X size={11} />
              </button>
            )}
          </div>
        </div>
      </div>

      {s && (
        <div className="summary-strip">
          <div className="summary-metrics">
            <span className="summary-metric">
              <span className="k">Market Δ (CAD)</span>
              <span className={s.market_delta_cad >= 0 ? 'pos' : 'neg'}>
                {s.market_delta_cad >= 0 ? '+' : '−'}{formatMoney(Math.abs(s.market_delta_cad), 'CAD', hideBalances)} ({s.market_delta_pct >= 0 ? '+' : ''}{s.market_delta_pct.toFixed(1)}%)
              </span>
            </span>
            <span className="summary-metric">
              <span className="k">Book Δ</span>
              <span className="muted">
                {s.book_delta_cad >= 0 ? '+' : '−'}{formatMoney(Math.abs(s.book_delta_cad), 'CAD', hideBalances)}
              </span>
            </span>
            <span className="summary-metric">
              <span className="k">Price Move</span>
              <span className={s.price_move_cad >= 0 ? 'pos' : 'neg'}>
                {s.price_move_cad >= 0 ? '+' : '−'}{formatMoney(Math.abs(s.price_move_cad), 'CAD', hideBalances)}
              </span>
            </span>
          </div>

          <div className="flow-pills" role="group" aria-label="Diff status filter">
            <button type="button" className={cn('flow-pill', statusFilter === 'ALL' && 'active')} onClick={() => setStatusFilter('ALL')}>
              All <span className="cnt">{diffData.changes.length}</span>
            </button>
            <button type="button" className={cn('flow-pill', statusFilter === 'added' && 'active')} onClick={() => setStatusFilter(statusFilter === 'added' ? 'ALL' : 'added')}>
              New <span className="cnt">{s.added_count}</span>
            </button>
            <button type="button" className={cn('flow-pill', statusFilter === 'removed' && 'active')} onClick={() => setStatusFilter(statusFilter === 'removed' ? 'ALL' : 'removed')}>
              Exited <span className="cnt">{s.removed_count}</span>
            </button>
            <button type="button" className={cn('flow-pill', statusFilter === 'increased' && 'active')} onClick={() => setStatusFilter(statusFilter === 'increased' ? 'ALL' : 'increased')}>
              Up <span className="cnt">{s.increased_count}</span>
            </button>
            <button type="button" className={cn('flow-pill', statusFilter === 'decreased' && 'active')} onClick={() => setStatusFilter(statusFilter === 'decreased' ? 'ALL' : 'decreased')}>
              Down <span className="cnt">{s.decreased_count}</span>
            </button>
          </div>
        </div>
      )}

      <div className="table-wrap table-scroll" tabIndex={0} role="region" aria-label="Snapshot diff">
        <table className="dense">
          <thead>
            <tr>
              <SortTh column="status" sort={sort} onSort={onSort} style={{ width: 58 }}>State</SortTh>
              <SortTh column="ticker" sort={sort} onSort={onSort} style={{ width: 82 }}>Ticker</SortTh>
              <SortTh column="asset_name" sort={sort} onSort={onSort}>Asset Name</SortTh>
              <SortTh column="account_name" sort={sort} onSort={onSort} style={{ width: 155 }}>Account</SortTh>
              <th scope="col" className="r" style={{ width: 130 }}>Qty (From → To)</th>
              <SortTh column="quantity_delta" sort={sort} onSort={onSort} align="right" style={{ width: 82 }}>Qty Δ</SortTh>
              <SortTh column="book_delta" sort={sort} onSort={onSort} align="right" style={{ width: 102 }}>Book Δ</SortTh>
              <SortTh column="market_delta_cad" sort={sort} onSort={onSort} align="right" style={{ width: 108 }}>Market Δ</SortTh>
              <SortTh column="market_delta_pct" sort={sort} onSort={onSort} align="right" style={{ width: 68 }}>Δ %</SortTh>
              <SortTh column="to_market" sort={sort} onSort={onSort} align="right" style={{ width: 106 }}>New Market</SortTh>
              <SortTh column="currency" sort={sort} onSort={onSort} style={{ width: 44 }}>Ccy</SortTh>
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => {
              const st = DIFF_STATUS_META[r.status] || { label: r.status, cls: 'pill-meta' };
              const acctLabel = r.account_name ? parseAccountLabel(r.account_name).label : '—';
              return (
                <tr key={`${r.ticker}-${r.currency}-${r.account_id || i}`}>
                  <td><span className={cn('pill', st.cls)}>{st.label}</span></td>
                  <td className="num"><strong>{r.ticker}</strong></td>
                  <td style={{ maxWidth: 220 }}>
                    <span className="truncate muted" title={r.asset_name}>{r.asset_name || '—'}</span>
                  </td>
                  <td style={{ maxWidth: 155 }}>
                    <span className="truncate muted" title={r.account_name || ''}>{acctLabel}</span>
                  </td>
                  <td className="num r muted">
                    {formatQuantity(r.from_quantity)} → {formatQuantity(r.to_quantity)}
                  </td>
                  <td className={cn('num r', r.quantity_delta > 0 ? 'pos' : (r.quantity_delta < 0 ? 'neg' : 'dim'))}>
                    {Math.abs(r.quantity_delta) < 1e-6 ? '—' : `${r.quantity_delta > 0 ? '+' : ''}${formatQuantity(r.quantity_delta)}`}
                  </td>
                  <td className={cn('num r', Math.abs(r.book_delta) < 0.01 ? 'dim' : 'muted')}>
                    {Math.abs(r.book_delta) < 0.01 ? '—' : `${r.book_delta > 0 ? '+' : '−'}${formatMoney(Math.abs(r.book_delta), r.currency, hideBalances)}`}
                  </td>
                  <td className={cn('num r', r.market_delta >= 0 ? 'pos' : 'neg')} style={{ fontWeight: 500 }}>
                    {r.market_delta >= 0 ? '+' : '−'}{formatMoney(Math.abs(r.market_delta), r.currency, hideBalances)}
                  </td>
                  <td className={cn('num r', r.market_delta_pct == null ? 'dim' : (r.market_delta_pct >= 0 ? 'pos' : 'neg'))}>
                    {r.market_delta_pct == null ? '—' : `${r.market_delta_pct >= 0 ? '+' : ''}${r.market_delta_pct.toFixed(1)}%`}
                  </td>
                  <td className="num r">{formatMoney(r.to_market, r.currency, hideBalances)}</td>
                  <td className="num muted">{r.currency}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {loading && <div className="loading label" style={{ padding: 'var(--sp-4)' }}>Computing snapshot diff…</div>}
        {!loading && rows.length === 0 && (
          <div className="label" style={{ padding: 'var(--sp-5)' }}>No position changes match this filter.</div>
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
