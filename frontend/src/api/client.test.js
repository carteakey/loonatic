import { beforeEach, describe, expect, it, vi } from 'vitest';

function installBrowserStubs() {
  const values = new Map();
  vi.stubGlobal('localStorage', {
    getItem: (key) => values.get(key) || null,
    setItem: (key, value) => values.set(key, value),
    removeItem: (key) => values.delete(key),
  });
  vi.stubGlobal('window', { location: { reload: vi.fn() } });
}

describe('API client parameter generation', () => {
  beforeEach(() => {
    vi.resetModules();
    vi.restoreAllMocks();
    installBrowserStubs();
  });

  it('omits empty ledger filters while preserving numeric zeroes', async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => ({ transactions: [] }) });
    vi.stubGlobal('fetch', fetchMock);
    const { api } = await import('./client');
    await api.getTransactions({ days: 30, search: '', amount_min: 0, category: null, offset: 0 });
    expect(fetchMock).toHaveBeenCalledWith(
      'http://localhost:8000/api/transactions?days=30&amount_min=0&offset=0',
      expect.objectContaining({ headers: { 'Content-Type': 'application/json' } }),
    );
  });

  it('builds export and split URLs with encoded parameters', async () => {
    const { api } = await import('./client');
    expect(api.exportTransactionsUrl({ search: 'Cafe & Co', page: 0 })).toContain('search=Cafe+%26+Co&page=0');
    expect(api.splitTransaction).toBeTypeOf('function');
  });

  it('exposes unsplit by parent id and has no dead transfer-rescan helper', async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => ({ status: 'unsplit' }) });
    vi.stubGlobal('fetch', fetchMock);
    const { api } = await import('./client');
    expect(api.redetectTransfers).toBeUndefined();
    await api.unsplitTransaction(42);
    expect(fetchMock).toHaveBeenCalledWith(
      'http://localhost:8000/api/transactions/42/unsplit',
      expect.objectContaining({ method: 'POST' }),
    );
  });
});

describe('API client multipart error handling', () => {
  beforeEach(() => {
    vi.resetModules();
    vi.restoreAllMocks();
    installBrowserStubs();
  });

  const csvFile = () => new File(['a,b\n1,2'], 'import.csv', { type: 'text/csv' });

  it('rejects uploadCSV on HTTP 400 with a detail message', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: false,
      status: 400,
      json: async () => ({ detail: 'Could not parse CSV' }),
    });
    vi.stubGlobal('fetch', fetchMock);
    const { api } = await import('./client');
    await expect(api.uploadCSV(csvFile())).rejects.toThrow('Could not parse CSV');
    expect(fetchMock).toHaveBeenCalledWith(
      'http://localhost:8000/api/import/csv',
      expect.objectContaining({ method: 'POST' }),
    );
  });

  it('rejects uploadWealthsimple on HTTP 400 with a detail message', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: false,
      status: 400,
      json: async () => ({ detail: 'Could not detect Wealthsimple export type' }),
    });
    vi.stubGlobal('fetch', fetchMock);
    const { api } = await import('./client');
    await expect(api.uploadWealthsimple(csvFile())).rejects.toThrow('Could not detect Wealthsimple export type');
    expect(fetchMock).toHaveBeenCalledWith(
      'http://localhost:8000/api/import/wealthsimple',
      expect.objectContaining({ method: 'POST' }),
    );
  });

  it('rejects previewWealthsimple on HTTP 400 with a detail message', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: false,
      status: 400,
      json: async () => ({ detail: 'Empty CSV' }),
    });
    vi.stubGlobal('fetch', fetchMock);
    const { api } = await import('./client');
    await expect(api.previewWealthsimple(csvFile())).rejects.toThrow('Empty CSV');
    expect(fetchMock).toHaveBeenCalledWith(
      'http://localhost:8000/api/import/wealthsimple/preview',
      expect.objectContaining({ method: 'POST' }),
    );
  });

  it('sends replace_scope with Wealthsimple uploads and resolves the parsed body', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({ type: 'holdings', imported: 3, removed: 1 }),
    });
    vi.stubGlobal('fetch', fetchMock);
    const { api } = await import('./client');
    await expect(api.uploadWealthsimple(csvFile(), { replaceScope: 'whole_portfolio' })).resolves.toEqual({
      type: 'holdings',
      imported: 3,
      removed: 1,
    });
    const body = fetchMock.mock.calls[0][1].body;
    expect(body.get('replace_scope')).toBe('whole_portfolio');
    expect(body.get('file')).toBeTruthy();
  });
});
