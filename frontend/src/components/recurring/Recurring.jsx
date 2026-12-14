import { useEffect, useMemo, useState } from 'react';
import { Search, X } from 'lucide-react';
import { api } from '../../api/client';
import { useStore } from '../../store/ledger';
import { cn, formatDateCompact, formatMoney } from '../../utils/format';
import SortTh from '../common/SortTh';

const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' });

function daysUntil(dateStr) {
  if (!dateStr) return null;
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const target = new Date(`${dateStr}T00:00:00`);
  return Math.round((target - today) / 86400000);
}

export default function Recurring() {
  const hideBalances = useStore((s) => s.hideBalances);
  const jumpToLedger = useStore((s) => s.jumpToLedger);
  const [data, setData] = useState(null);
  const [categories, setCategories] = useState([]);
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState('ALL');
  const [search, setSearch] = useState('');
  const [sort, setSort] = useState({ by: 'annual_cost', dir: 'desc' });

  const load = () => {
    setLoading(true);
    Promise.all([
      api.getRecurring().catch((e) => ({ error: e.message })),
      api.getCategories().then((d) => d.categories || []).catch(() => []),
    ]).then(([rec, cats]) => {
      setData(rec);
      setCategories(cats);
      setLoading(false);
    });
  };

  useEffect(() => { load(); }, []);

  const rows = useMemo(() => {
    const list = (data?.recurring || []).map((r) => ({
      ...r,
      monthly_eq: (Number(r.annual_cost) || 0) / 12,
      days_until: daysUntil(r.next_estimated),
    }));
    const needle = search.trim().toLowerCase();
    const filtered = list.filter((r) => {
      if (filter !== 'ALL' && r.category !== filter) return false;
      if (needle) {
        const hay = `${r.display_name} ${r.merchant} ${r.category}`.toLowerCase();
        if (!hay.includes(needle)) return false;
      }
      return true;
    });

    const factor = sort.dir === 'asc' ? 1 : -1;
    const textCols = new Set(['display_name', 'category', 'last_charge', 'next_estimated']);
    return filtered.sort((a, b) => {
      if (textCols.has(sort.by)) {
        return factor * collator.compare(a[sort.by] || '', b[sort.by] || '');
      }
      return factor * ((Number(a[sort.by]) || 0) - (Number(b[sort.by]) || 0));
    });
  }, [data, filter, search, sort]);

  const counts = useMemo(() => {
    const out = { ALL: 0 };
    for (const r of data?.recurring || []) {
      out.ALL += 1;
      out[r.category] = (out[r.category] || 0) + 1;
    }
    return out;
  }, [data]);

  const chipOrder = useMemo(() => {
    const present = new Set(Object.keys(counts).filter((k) => k !== 'ALL'));
    const ordered = categories.filter((c) => present.has(c.name)).map((c) => c.name);
    for (const k of present) if (!ordered.includes(k)) ordered.push(k);
    return ordered;
  }, [categories, counts]);

  const toggleSort = (col) => {
    setSort((curr) => (curr.by === col && curr.dir === 'desc' ? { by: col, dir: 'asc' } : { by: col, dir: 'desc' }));
  };

  const updateCategory = async (row, newCategory) => {
    setData((d) => ({
      ...d,
      recurring: d.recurring.map((r) =>
        r.merchant === row.merchant ? { ...r, category: newCategory } : r
      ),
    }));
    try {
      await api.createRule({ pattern: row.merchant, category: newCategory, priority: 1 });
    } catch (e) {
      console.error('save rule failed', e);
    }
  };

  if (loading && !data) return <div className="loading label">Scanning…</div>;
  if (data?.error) return (
    <div className="block" style={{ borderColor: 'var(--neg)' }}>
      <div className="label neg">Error</div>
      <div className="num" style={{ fontSize: 12, marginTop: 6 }}>{data.error}</div>
    </div>
  );

  const byCategory = data?.by_category || {};
  const visibleAnnual = rows.reduce((s, r) => s + (r.annual_cost || 0), 0);
  const visibleMonthly = visibleAnnual / 12;

  return (
    <>
      <div className="hero-stat" style={{ padding: 'var(--sp-4)', marginBottom: 'var(--sp-4)' }}>
        <div className="hero-stat-top">
          <div className="l">Recurring · Monthly Run-Rate</div>
          <button type="button" className="btn btn-sm btn-ghost" onClick={load}>Rescan</button>
        </div>
        <div className="v" style={{ fontSize: 44 }}>{formatMoney(data?.total_monthly ?? 0, 'CAD', hideBalances)}</div>
        <div className="d" style={{ marginTop: 'var(--sp-2)', paddingTop: 'var(--sp-2)' }}>
          {formatMoney(data?.total_annual ?? 0, 'CAD', hideBalances)} annual · {data?.count ?? 0} detected ·
          <span className="muted"> ≥3 charges, 5–45d cadence, ±15% variance</span>
        </div>
      </div>

      {Object.keys(byCategory).length > 0 && (
        <div className="kpi-row" style={{ gridTemplateColumns: `repeat(${Math.min(Object.keys(byCategory).length, 4)}, 1fr)`, marginBottom: 'var(--sp-4)' }}>
          {Object.entries(byCategory).slice(0, 4).map(([cat, annual]) => (
            <div key={cat} className="kpi">
              <div className="l">{cat}</div>
              <div className="v">{formatMoney(annual, 'CAD', hideBalances)}</div>
              <div className="d muted">{formatMoney(annual / 12, 'CAD', hideBalances)}/mo</div>
            </div>
          ))}
        </div>
      )}

      <div className="ledger-controls">
        <div className="ledger-controls-row">
          <div className="search-box">
            <Search size={12} aria-hidden="true" />
            <input
              type="search"
              placeholder="Filter recurring merchants…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              aria-label="Filter recurring merchants"
            />
            {search && (
              <button type="button" className="search-box-clear" onClick={() => setSearch('')} aria-label="Clear search">
                <X size={11} />
              </button>
            )}
          </div>

          <div className="flow-pills">
            <button
              type="button"
              className={cn('flow-pill', filter === 'ALL' && 'active')}
              onClick={() => setFilter('ALL')}
            >
              All <span className="cnt">{counts.ALL || 0}</span>
            </button>
            {chipOrder.map((name) => {
              const cat = categories.find((c) => c.name === name);
              return (
                <button
                  key={name}
                  type="button"
                  className={cn('flow-pill', filter === name && 'active')}
                  onClick={() => setFilter(filter === name ? 'ALL' : name)}
                >
                  {cat?.icon && <span>{cat.icon}</span>} {name}
                  {counts[name] > 0 && <span className="cnt">{counts[name]}</span>}
                </button>
              );
            })}
          </div>
        </div>
      </div>

      {rows.length === 0 ? (
        <div className="label" style={{ padding: 'var(--sp-5)' }}>
          {filter === 'ALL' && !search
            ? 'Nothing detected yet. Import a few months of transactions first.'
            : 'No recurring charges match the current filter.'}
        </div>
      ) : (
        <div className="table-wrap table-scroll" tabIndex={0} role="region" aria-label="Recurring charges">
          <table className="dense">
            <thead>
              <tr>
                <SortTh column="display_name" sort={sort} onSort={toggleSort}>Merchant</SortTh>
                <SortTh column="category" sort={sort} onSort={toggleSort} style={{ width: 170 }}>Category</SortTh>
                <SortTh column="avg_amount" sort={sort} onSort={toggleSort} align="right" style={{ width: 108 }}>Avg Charge</SortTh>
                <SortTh column="cadence_days" sort={sort} onSort={toggleSort} align="right" style={{ width: 78 }}>Cadence</SortTh>
                <SortTh column="monthly_eq" sort={sort} onSort={toggleSort} align="right" style={{ width: 108 }}>Monthly Eq</SortTh>
                <SortTh column="annual_cost" sort={sort} onSort={toggleSort} align="right" style={{ width: 112 }}>Annual</SortTh>
                <SortTh column="last_charge" sort={sort} onSort={toggleSort} style={{ width: 92 }}>Last</SortTh>
                <SortTh column="next_estimated" sort={sort} onSort={toggleSort} style={{ width: 126 }}>Next Est.</SortTh>
                <SortTh column="count" sort={sort} onSort={toggleSort} align="right" style={{ width: 46 }}>N</SortTh>
              </tr>
            </thead>
            <tbody>
              {rows.map((s) => (
                <tr key={s.merchant}>
                  <td>
                    <button
                      type="button"
                      className="cell-link"
                      style={{ fontWeight: 500 }}
                      title={`View ${s.display_name} in Ledger`}
                      onClick={() => jumpToLedger({ search: s.display_name, days: 365, periodKey: '365' })}
                    >
                      {s.display_name}
                    </button>
                  </td>
                  <td>
                    <select
                      value={s.category}
                      onChange={(e) => updateCategory(s, e.target.value)}
                      className="cat-select"
                      aria-label={`Category for ${s.display_name}`}
                    >
                      {categories.map((c) => (
                        <option key={c.id} value={c.name}>
                          {c.icon ? `${c.icon} ` : ''}{c.name}
                        </option>
                      ))}
                      {!categories.some((c) => c.name === s.category) && (
                        <option value={s.category}>{s.category}</option>
                      )}
                    </select>
                  </td>
                  <td className="num r neg">−{formatMoney(s.avg_amount, s.currency, hideBalances)}</td>
                  <td className="num r muted">{s.cadence_days}d</td>
                  <td className="num r muted">{formatMoney(s.monthly_eq, s.currency, hideBalances)}</td>
                  <td className="num r"><strong>{formatMoney(s.annual_cost, s.currency, hideBalances)}</strong></td>
                  <td className="num muted">{formatDateCompact(s.last_charge)}</td>
                  <td className="num">
                    <span>{formatDateCompact(s.next_estimated)}</span>
                    {s.days_until !== null && s.days_until >= 0 && s.days_until <= 7 && (
                      <span className="pill pill-pending" style={{ marginLeft: 5 }}>{s.days_until}d</span>
                    )}
                  </td>
                  <td className="num r muted">{s.count}×</td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr>
                <td colSpan={4} className="muted">Total ({rows.length} recurring)</td>
                <td className="num r">{formatMoney(visibleMonthly, 'CAD', hideBalances)}</td>
                <td className="num r">{formatMoney(visibleAnnual, 'CAD', hideBalances)}</td>
                <td colSpan={3} />
              </tr>
            </tfoot>
          </table>
        </div>
      )}
    </>
  );
}
