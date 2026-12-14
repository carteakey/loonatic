import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { Check, ChevronDown, Layers, Search, Wallet, X } from 'lucide-react';
import { cn, formatAccountType, formatMoney, parseAccountLabel } from '../../utils/format';

export default function AccountPicker({
  accounts = [],
  value = '',
  includeOffBudget = false,
  onChange,
  mode = 'ledger',
  hideBalances = false,
  className = '',
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [activeIndex, setActiveIndex] = useState(0);
  const [alignRight, setAlignRight] = useState(false);

  const rootRef = useRef(null);
  const triggerRef = useRef(null);
  const inputRef = useRef(null);
  const listId = useId();

  const selectedAccount = useMemo(
    () => accounts.find((a) => String(a.id) === String(value)) || null,
    [accounts, value],
  );

  const onBudgetAccounts = useMemo(() => accounts.filter((a) => a.on_budget), [accounts]);
  const offBudgetAccounts = useMemo(() => accounts.filter((a) => !a.on_budget), [accounts]);

  const budgetTxTotal = useMemo(
    () => onBudgetAccounts.reduce((s, a) => s + (a.transaction_count || 0), 0),
    [onBudgetAccounts],
  );
  const allTxTotal = useMemo(
    () => accounts.reduce((s, a) => s + (a.transaction_count || 0), 0),
    [accounts],
  );
  const allHoldingsTotal = useMemo(
    () => accounts.reduce((s, a) => s + (a.holding_count || 0), 0),
    [accounts],
  );

  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) return accounts;
    return accounts.filter((a) => {
      const typeInfo = formatAccountType(a.account_type);
      const hay = `${a.name} ${a.institution} ${typeInfo.label} ${typeInfo.short} ${a.currency}`.toLowerCase();
      return hay.includes(needle);
    });
  }, [accounts, query]);

  const flatOptions = useMemo(() => {
    const opts = [];
    if (!query.trim()) {
      if (mode === 'ledger') {
        opts.push({
          key: '__budget__',
          kind: 'scope',
          label: 'Budget Accounts',
          sub: `${onBudgetAccounts.length} on-budget`,
          count: budgetTxTotal,
          countUnit: 'tx',
          selected: !value && !includeOffBudget,
          apply: () => onChange({ accountId: '', includeOffBudget: false }),
        });
        if (offBudgetAccounts.length > 0) {
          opts.push({
            key: '__all__',
            kind: 'scope',
            label: 'All Accounts (incl. Off-Budget)',
            sub: `${accounts.length} total`,
            count: allTxTotal,
            countUnit: 'tx',
            selected: !value && includeOffBudget,
            apply: () => onChange({ accountId: '', includeOffBudget: true }),
          });
        }
      } else {
        opts.push({
          key: '__all__',
          kind: 'scope',
          label: 'All Investment Accounts',
          sub: `${accounts.length} accounts`,
          count: allHoldingsTotal,
          countUnit: 'pos',
          selected: !value,
          apply: () => onChange({ accountId: '' }),
        });
      }
    }

    const pushGroup = (groupName, list) => {
      list.forEach((a, idx) => {
        const parsed = parseAccountLabel(a.name);
        const typeInfo = formatAccountType(a.account_type);
        opts.push({
          key: `acct-${a.id}`,
          kind: 'account',
          group: idx === 0 ? groupName : null,
          account: a,
          label: parsed.label,
          code: parsed.code,
          typeShort: typeInfo.short,
          count: mode === 'holdings' ? (a.holding_count || 0) : (a.transaction_count || 0),
          countUnit: mode === 'holdings' ? 'pos' : 'tx',
          selected: String(value) === String(a.id),
          apply: () => onChange({ accountId: String(a.id), includeOffBudget }),
        });
      });
    };

    if (mode === 'ledger') {
      const budgetList = filtered.filter((a) => a.on_budget);
      const offList = filtered.filter((a) => !a.on_budget);
      if (budgetList.length) pushGroup(`On Budget · ${budgetList.length}`, budgetList);
      if (offList.length) pushGroup(`Investments & Off-Budget · ${offList.length}`, offList);
    } else {
      if (filtered.length) pushGroup(`Accounts · ${filtered.length}`, filtered);
    }

    return opts;
  }, [
    accounts,
    allHoldingsTotal,
    allTxTotal,
    budgetTxTotal,
    filtered,
    includeOffBudget,
    mode,
    offBudgetAccounts.length,
    onBudgetAccounts.length,
    onChange,
    query,
    value,
  ]);

  useEffect(() => {
    if (!open) return;
    setActiveIndex(Math.max(0, flatOptions.findIndex((o) => o.selected)));
    if (rootRef.current) {
      const rect = rootRef.current.getBoundingClientRect();
      setAlignRight(rect.left + 400 > window.innerWidth - 16);
    }
    const timer = window.requestAnimationFrame(() => inputRef.current?.focus());
    const onPointerDown = (e) => {
      if (rootRef.current && !rootRef.current.contains(e.target)) setOpen(false);
    };
    const onKeyDown = (e) => {
      if (e.key === 'Escape') {
        setOpen(false);
        triggerRef.current?.focus();
      }
    };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      window.cancelAnimationFrame(timer);
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [open]);

  useEffect(() => {
    setActiveIndex(0);
  }, [query]);

  const selectOption = (opt) => {
    if (!opt) return;
    opt.apply();
    setOpen(false);
    setQuery('');
    triggerRef.current?.focus();
  };

  const handleKeyDown = (e) => {
    if (!open) {
      if (e.key === 'ArrowDown' || e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        setOpen(true);
      }
      return;
    }
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setActiveIndex((i) => Math.min(flatOptions.length - 1, i + 1));
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setActiveIndex((i) => Math.max(0, i - 1));
    } else if (e.key === 'Enter') {
      e.preventDefault();
      selectOption(flatOptions[activeIndex]);
    }
  };

  const selectedParsed = selectedAccount ? parseAccountLabel(selectedAccount.name) : null;
  const selectedType = selectedAccount ? formatAccountType(selectedAccount.account_type) : null;

  const triggerTitle = selectedAccount
    ? `${selectedAccount.institution} · ${selectedAccount.name} (${selectedAccount.currency})`
    : mode === 'ledger'
      ? (includeOffBudget ? 'All accounts including off-budget' : 'All on-budget accounts')
      : 'All investment accounts';

  return (
    <div ref={rootRef} className={cn('acct-picker', open && 'open', className)}>
      <div className="acct-picker-trigger-wrap">
        <button
          ref={triggerRef}
          type="button"
          className={cn('acct-picker-trigger', (selectedAccount || includeOffBudget) && 'has-selection')}
          aria-expanded={open}
          aria-controls={listId}
          aria-haspopup="listbox"
          title={triggerTitle}
          onClick={() => setOpen((prev) => !prev)}
          onKeyDown={handleKeyDown}
        >
          <span className="acct-picker-icon" aria-hidden="true">
            {selectedAccount ? <Wallet size={12} /> : <Layers size={12} />}
          </span>
          {selectedAccount ? (
            <>
              <span className="pill pill-type">{selectedType.short}</span>
              <span className="acct-picker-label">{selectedParsed.label}</span>
              {!selectedAccount.on_budget && mode === 'ledger' && (
                <span className="pill pill-off">OFF</span>
              )}
              <span className={cn('acct-picker-bal num', selectedAccount.balance < 0 ? 'neg' : 'muted')}>
                {formatMoney(selectedAccount.balance, selectedAccount.currency, hideBalances)}
              </span>
            </>
          ) : mode === 'ledger' ? (
            <>
              <span className="acct-picker-label">
                {includeOffBudget ? 'All Accounts' : 'Budget Accounts'}
              </span>
              <span className="pill pill-meta">
                {includeOffBudget ? `${accounts.length}` : `${onBudgetAccounts.length}/${accounts.length}`}
              </span>
            </>
          ) : (
            <>
              <span className="acct-picker-label">All Accounts</span>
              <span className="pill pill-meta">{accounts.length}</span>
            </>
          )}
          <ChevronDown size={13} className="acct-picker-caret" aria-hidden="true" />
        </button>

        {(selectedAccount || (mode === 'ledger' && includeOffBudget)) && (
          <button
            type="button"
            className="acct-picker-clear"
            aria-label="Reset account filter"
            title="Reset to default scope"
            onClick={(e) => {
              e.stopPropagation();
              onChange({ accountId: '', includeOffBudget: false });
            }}
          >
            <X size={12} />
          </button>
        )}
      </div>

      {open && (
        <div
          id={listId}
          role="listbox"
          aria-label="Select account"
          className={cn('acct-popover', alignRight && 'align-right')}
        >
          <div className="acct-popover-search">
            <Search size={12} className="muted" aria-hidden="true" />
            <input
              ref={inputRef}
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder="Filter accounts, type, or ID…"
              aria-label="Filter accounts"
            />
            {query && (
              <button type="button" className="acct-search-clear" onClick={() => setQuery('')} aria-label="Clear search">
                <X size={11} />
              </button>
            )}
          </div>

          <div className="acct-popover-list">
            {flatOptions.length === 0 ? (
              <div className="acct-popover-empty">No accounts match &ldquo;{query}&rdquo;.</div>
            ) : (
              flatOptions.map((opt, idx) => (
                <div key={opt.key}>
                  {opt.group && <div className="acct-popover-group">{opt.group}</div>}
                  <button
                    type="button"
                    role="option"
                    aria-selected={opt.selected}
                    className={cn(
                      'acct-option',
                      opt.selected && 'selected',
                      idx === activeIndex && 'highlighted',
                    )}
                    onMouseEnter={() => setActiveIndex(idx)}
                    onClick={() => selectOption(opt)}
                  >
                    <span className="acct-option-check" aria-hidden="true">
                      {opt.selected ? <Check size={12} /> : null}
                    </span>

                    {opt.kind === 'scope' ? (
                      <div className="acct-option-main">
                        <span className="acct-option-name">{opt.label}</span>
                        <span className="acct-option-sub">{opt.sub}</span>
                      </div>
                    ) : (
                      <div className="acct-option-main">
                        <span className="pill pill-type">{opt.typeShort}</span>
                        <span className="acct-option-name" title={opt.account.name}>{opt.label}</span>
                        {opt.code && <span className="acct-option-code num">{opt.code}</span>}
                      </div>
                    )}

                    <div className="acct-option-meta num">
                      <span className="acct-option-count">
                        {opt.count.toLocaleString('en-CA')} {opt.countUnit}
                      </span>
                      {opt.kind === 'account' && (
                        <span className={cn('acct-option-bal', opt.account.balance < 0 && 'neg')}>
                          {formatMoney(opt.account.balance, opt.account.currency, hideBalances)}
                        </span>
                      )}
                    </div>
                  </button>
                </div>
              ))
            )}
          </div>
        </div>
      )}
    </div>
  );
}
