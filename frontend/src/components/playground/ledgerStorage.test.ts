// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { emptyPlaygroundConfig } from './types';
import { loadLedgerEntries, MAX_ENTRIES, saveLedgerEntries, type LedgerEntry } from './ledgerStorage';

const entry = (id: string, over: Partial<LedgerEntry> = {}): LedgerEntry => ({
  id,
  ranAt: 1,
  status: 'ok',
  model: 'm',
  config: emptyPlaygroundConfig(),
  ...over,
});

const setBoot = (boot: unknown) => {
  (window as unknown as { frappe?: unknown }).frappe = boot === undefined ? undefined : { boot };
};

beforeEach(() => {
  window.localStorage.clear();
  setBoot({ sitename: 's1', user: { name: 'a@x.com' } });
  vi.restoreAllMocks();
});

describe('ledgerStorage', () => {
  it('round-trips entries', () => {
    saveLedgerEntries([entry('a'), entry('b')]);
    expect(loadLedgerEntries().map((e) => e.id)).toEqual(['a', 'b']);
  });

  it('returns [] when nothing is stored', () => {
    expect(loadLedgerEntries()).toEqual([]);
  });

  it('caps stored and loaded entries at MAX_ENTRIES', () => {
    expect(MAX_ENTRIES).toBe(50);
    saveLedgerEntries(Array.from({ length: 80 }, (_, i) => entry(`e${i}`)));
    const loaded = loadLedgerEntries();
    expect(loaded).toHaveLength(50);
    expect(loaded[0].id).toBe('e0');
    const key = Object.keys(window.localStorage)[0];
    window.localStorage.setItem(key, JSON.stringify(Array.from({ length: 70 }, (_, i) => entry(`x${i}`))));
    expect(loadLedgerEntries()).toHaveLength(50);
  });

  it.each(['{not json', 'null', '"str"', '{"a":1}', '42'])('tolerates corrupt payload %s', (raw) => {
    saveLedgerEntries([entry('a')]);
    window.localStorage.setItem(Object.keys(window.localStorage)[0], raw);
    expect(loadLedgerEntries()).toEqual([]);
  });

  it('drops malformed rows but keeps valid ones', () => {
    saveLedgerEntries([entry('ok')]);
    const key = Object.keys(window.localStorage)[0];
    const rows = [null, 7, { id: 5, config: {} }, { id: 'noconfig' }, entry('ok')];
    window.localStorage.setItem(key, JSON.stringify(rows));
    expect(loadLedgerEntries().map((e) => e.id)).toEqual(['ok']);
  });

  it('isolates entries per site and per user', () => {
    saveLedgerEntries([entry('mine')]);
    setBoot({ sitename: 's1', user: { name: 'b@x.com' } });
    expect(loadLedgerEntries()).toEqual([]);
    setBoot({ sitename: 's2', user: { name: 'a@x.com' } });
    expect(loadLedgerEntries()).toEqual([]);
    setBoot({ sitename: 's1', user: { name: 'a@x.com' } });
    expect(loadLedgerEntries()).toHaveLength(1);
  });

  it('falls back to a shared site.user key when boot is missing (documented leak across users)', () => {
    setBoot(undefined);
    saveLedgerEntries([entry('shared')]);
    expect(Object.keys(window.localStorage)).toEqual(['huf.playground.run-ledger.site.user']);
    setBoot({});
    expect(loadLedgerEntries().map((e) => e.id)).toEqual(['shared']);
  });

  it('swallows storage quota errors on save', () => {
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new DOMException('full', 'QuotaExceededError');
    });
    expect(() => saveLedgerEntries([entry('a')])).not.toThrow();
  });

  it('returns [] when reading storage throws', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('blocked');
    });
    expect(loadLedgerEntries()).toEqual([]);
  });
});
