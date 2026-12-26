import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('@/lib/frappe-sdk', () => ({
  db: { getDocList: vi.fn().mockResolvedValue([]), getCount: vi.fn().mockResolvedValue(0) },
  call: { get: vi.fn(), post: vi.fn() },
}));
vi.mock('./utilsApi', () => ({ fetchPaginatedCount: vi.fn().mockResolvedValue(0) }));
import { db } from '@/lib/frappe-sdk';
import { getModels } from './providerApi';

const filtersOf = () => vi.mocked(db.getDocList).mock.calls.at(-1)?.[1]?.filters as unknown[];

describe('getModels hides catalog-disabled models', () => {
  beforeEach(() => vi.clearAllMocks());

  it('excludes disabled rows for the provider picker', async () => {
    await getModels('HUF Inference');
    expect(filtersOf()).toContainEqual(['disabled', '=', 0]);
  });

  it('excludes disabled rows for paginated pickers', async () => {
    await getModels({ provider: 'HUF Inference', modality: 'Text' });
    expect(filtersOf()).toContainEqual(['disabled', '=', 0]);
  });

  it('keeps them for the admin models list', async () => {
    await getModels({ includeDisabled: true });
    expect(filtersOf() ?? []).not.toContainEqual(['disabled', '=', 0]);
  });
});
