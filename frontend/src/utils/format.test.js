import { describe, expect, it } from 'vitest';
import {
  cn,
  formatAccountType,
  formatCategoryReason,
  formatDate,
  formatDateCompact,
  formatDelta,
  formatMoney,
  formatQuantity,
  formatSource,
  parseAccountLabel,
} from './format';

describe('format utilities', () => {
  it('formats hidden money without leaking the amount', () => {
    expect(formatMoney(123.45, 'CAD', true)).toBe('••••••');
  });

  it('formats signed deltas', () => {
    expect(formatDelta(2.34)).toBe('▲ 2.3%');
    expect(formatDelta(-1.25)).toBe('▼ 1.3%');
  });

  it('formats dates without timezone drift', () => {
    expect(formatDate('2026-04-28')).toBe('Apr 28');
    expect(formatDateCompact('2026-11-30T12:00:00Z')).toBe('2026-11-30');
  });

  it('joins class names while ignoring falsey values', () => {
    expect(cn('a', null, 'b', false, '')).toBe('a b');
  });

  it('parses verbose Wealthsimple account names into label and compact code', () => {
    expect(parseAccountLabel('Non-Registered — Self-Directed (HQ4J5Y704CAD)')).toEqual({
      label: 'Non-Registered — Self-Directed',
      code: 'HQ4J5Y704',
    });
    expect(parseAccountLabel('Wealthsimple Visa')).toEqual({
      label: 'Wealthsimple Visa',
      code: '',
    });
  });

  it('formats quantities, account types, sources, and category reasons concisely', () => {
    expect(formatQuantity(10)).toBe('10');
    expect(formatQuantity(0.4258)).toBe('0.4258');
    expect(formatAccountType('credit_card').short).toBe('CC');
    expect(formatSource('wealthsimple').short).toBe('WS');
    expect(formatCategoryReason('provider_category').short).toBe('PROV');
  });
});
