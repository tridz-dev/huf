import { afterEach, describe, expect, it, vi } from 'vitest';

const get = vi.hoisted(() => vi.fn());
vi.mock('@/lib/frappe-sdk', () => ({ call: { get } }));

import { loadParallelEnabled, resetParallelEnabled } from './useParallelEnabled';

afterEach(() => {
  resetParallelEnabled();
  get.mockReset();
});

describe('loadParallelEnabled', () => {
  it('reads the read-only status endpoint, not Agent Settings', async () => {
    get.mockResolvedValue({ message: { enabled: true } });
    expect(await loadParallelEnabled()).toBe(true);
    expect(get).toHaveBeenCalledWith('huf.ai.flow.parallel.status.get_parallel_status');
  });

  it('caches the answer and treats a failed lookup as off', async () => {
    get.mockResolvedValue({ message: { enabled: false } });
    await loadParallelEnabled();
    await loadParallelEnabled();
    expect(get).toHaveBeenCalledTimes(1);
    resetParallelEnabled();
    get.mockRejectedValue(new Error('denied'));
    expect(await loadParallelEnabled()).toBe(false);
  });
});
