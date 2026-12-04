// @vitest-environment jsdom
import { act, renderHook, waitFor } from '@testing-library/react';
import { StrictMode } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { useInfiniteScroll } from './useInfiniteScroll';

type Params = { search?: string; status?: string };

function deferred<T>() {
  let resolve!: (v: T) => void;
  let reject!: (e: Error) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

describe('useInfiniteScroll first-page races', () => {
  it('keeps one pending first-page request during Strict Mode replay', async () => {
    const page = deferred<{ data: string[]; hasMore: boolean }>();
    const fetchFn = vi.fn(() => page.promise);
    const { result } = renderHook(
      () => useInfiniteScroll<Params, string>({ fetchFn, initialParams: {} }),
      { wrapper: StrictMode },
    );

    expect(fetchFn).toHaveBeenCalledTimes(1);
    await act(async () => page.resolve({ data: ['first'], hasMore: false }));
    expect(result.current.items).toEqual(['first']);
    expect(fetchFn).toHaveBeenCalledTimes(1);
  });

  it('applies a filter set while the first load is still running (reload with ?status=Failed)', async () => {
    const calls: Array<{ status?: string; d: ReturnType<typeof deferred<{ data: string[]; hasMore: boolean; total: number }>> }> = [];
    const fetchFn = (params: Params) => {
      const d = deferred<{ data: string[]; hasMore: boolean; total: number }>();
      calls.push({ status: params.status, d });
      return d.promise;
    };
    const { result } = renderHook(() => useInfiniteScroll<Params, string>({ fetchFn, initialParams: {}, debounceMs: 20 }));
    expect(calls).toHaveLength(1);
    act(() => result.current.setFilter('status', 'Failed'));
    await waitFor(() => expect(calls).toHaveLength(2));
    expect(calls[1].status).toBe('Failed');
    // The slow unfiltered answer arrives last: it must not replace the filtered list.
    await act(async () => {
      calls[1].d.resolve({ data: ['failed-run'], hasMore: false, total: 1 });
    });
    await act(async () => {
      calls[0].d.resolve({ data: ['ok-run-1', 'ok-run-2'], hasMore: false, total: 2 });
    });
    await waitFor(() => expect(result.current.items).toEqual(['failed-run']));
    expect(result.current.initialLoading).toBe(false);
  });

  it('applies a search typed while the first load is running', async () => {
    const seen: Array<string | undefined> = [];
    const fetchFn = async (params: Params) => {
      seen.push(params.search);
      await new Promise((r) => setTimeout(r, 60));
      return { data: [params.search ?? 'all'], hasMore: false, total: 1 };
    };
    const { result } = renderHook(() => useInfiniteScroll<Params, string>({ fetchFn, initialParams: {}, debounceMs: 10 }));
    act(() => result.current.setSearch('uiv-wp5'));
    await waitFor(() => expect(result.current.items).toEqual(['uiv-wp5']));
    expect(seen).toEqual([undefined, 'uiv-wp5']);
  });

  it('settles loading when the newer request fails, and ignores the older answer that arrives afterwards', async () => {
    const calls: Array<{ status?: string; d: ReturnType<typeof deferred<{ data: string[]; hasMore: boolean; total: number }>> }> = [];
    const fetchFn = (params: Params) => {
      const d = deferred<{ data: string[]; hasMore: boolean; total: number }>();
      calls.push({ status: params.status, d });
      return d.promise;
    };
    const { result } = renderHook(() => useInfiniteScroll<Params, string>({ fetchFn, initialParams: {}, debounceMs: 20 }));
    act(() => result.current.setFilter('status', 'Failed'));
    await waitFor(() => expect(calls).toHaveLength(2));
    expect(result.current.loading).toBe(true);
    await act(async () => {
      calls[1].d.reject(new Error('boom'));
    });
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.initialLoading).toBe(false);
    expect(result.current.error?.message).toBe('boom');
    await act(async () => {
      calls[0].d.resolve({ data: ['stale'], hasMore: false, total: 1 });
    });
    expect(result.current.items).toEqual([]);
    expect(result.current.loading).toBe(false);
  });
});

describe('useInfiniteScroll append recovery', () => {
  it('retains the page and cursor after append failure, serializes retries, and ignores stale append results after reset', async () => {
    type Response = { data: string[]; hasMore: boolean; total: number };
    const calls: Array<{ start: number; d: ReturnType<typeof deferred<Response>> }> = [];
    const fetchFn = (params: Params & { start?: number }) => {
      const d = deferred<Response>();
      calls.push({ start: params.start ?? -1, d });
      return d.promise;
    };
    const { result } = renderHook(() => useInfiniteScroll<Params, string>({
      fetchFn,
      initialParams: {},
      pageSize: 20,
      debounceMs: 0,
      autoLoadMore: false,
    }));

    await waitFor(() => expect(calls).toHaveLength(1));
    await act(async () => calls[0].d.resolve({ data: ['first'], hasMore: true, total: 2 }));
    expect(result.current.items).toEqual(['first']);
    expect(result.current.hasMore).toBe(true);

    await act(async () => {
      const append = result.current.loadMore();
      calls[1].d.reject(new Error('page two failed'));
      await append;
    });
    expect(calls[1].start).toBe(20);
    expect(result.current.items).toEqual(['first']);
    expect(result.current.hasMore).toBe(true);
    expect(result.current.total).toBe(2);
    expect(result.current.error?.message).toBe('page two failed');

    await act(async () => {
      const firstRetry = result.current.loadMore();
      const duplicateRetry = result.current.loadMore();
      expect(calls).toHaveLength(3);
      expect(calls[2].start).toBe(20);
      calls[2].d.resolve({ data: ['second'], hasMore: true, total: 2 });
      await Promise.all([firstRetry, duplicateRetry]);
    });
    expect(result.current.items).toEqual(['first', 'second']);
    expect(result.current.error).toBeNull();

    let staleAppend!: ReturnType<typeof deferred<Response>>;
    await act(async () => {
      const append = result.current.loadMore();
      staleAppend = calls[3].d;
      const reset = result.current.reset();
      expect(calls[4].start).toBe(0);
      calls[4].d.resolve({ data: ['reset-first'], hasMore: true, total: 2 });
      await reset;
      staleAppend.reject(new Error('stale append failure'));
      await append;
    });
    expect(calls[3].start).toBe(40);
    expect(result.current.items).toEqual(['reset-first']);
    expect(result.current.error).toBeNull();
    expect(result.current.hasMore).toBe(true);

    await act(async () => {
      const next = result.current.loadMore();
      expect(calls[5].start).toBe(20);
      calls[5].d.resolve({ data: ['reset-second'], hasMore: false, total: 2 });
      await next;
    });
    expect(result.current.items).toEqual(['reset-first', 'reset-second']);
  });

  it('clears prior pages when a first-page reset fails even if more pages were available', async () => {
    type Response = { data: string[]; hasMore: boolean; total: number };
    const calls: Array<{ start: number; d: ReturnType<typeof deferred<Response>> }> = [];
    const fetchFn = (params: Params & { start?: number }) => {
      const d = deferred<Response>();
      calls.push({ start: params.start ?? -1, d });
      return d.promise;
    };
    const { result } = renderHook(() => useInfiniteScroll<Params, string>({
      fetchFn,
      initialParams: {},
      pageSize: 20,
      debounceMs: 0,
      autoLoadMore: false,
    }));

    await waitFor(() => expect(calls).toHaveLength(1));
    await act(async () => calls[0].d.resolve({ data: ['prior page'], hasMore: true, total: 3 }));
    expect(result.current.hasMore).toBe(true);

    let reset!: Promise<void>;
    await act(async () => {
      reset = result.current.reset();
    });
    await waitFor(() => expect(calls).toHaveLength(2));
    expect(calls[1].start).toBe(0);
    await act(async () => {
      calls[1].d.reject(new Error('first page unavailable'));
      await reset;
    });
    expect(result.current.items).toEqual([]);
    expect(result.current.hasMore).toBe(false);
    expect(result.current.total).toBeUndefined();
    expect(result.current.error?.message).toBe('first page unavailable');
  });

  it('refetches first-page errors when search and filter parameters change', async () => {
    type Response = { data: string[]; hasMore: boolean; total: number };
    const calls: Array<{ params: Params & { start?: number }; d: ReturnType<typeof deferred<Response>> }> = [];
    const fetchFn = (params: Params & { start?: number }) => {
      const d = deferred<Response>();
      calls.push({ params, d });
      return d.promise;
    };
    const { result } = renderHook(() => useInfiniteScroll<Params, string>({
      fetchFn,
      initialParams: {},
      pageSize: 20,
      debounceMs: 0,
      autoLoadMore: false,
    }));

    await waitFor(() => expect(calls).toHaveLength(1));
    await act(async () => calls[0].d.reject(new Error('initial request failed')));
    expect(result.current.error?.message).toBe('initial request failed');

    act(() => result.current.setSearch('quarterly'));
    await waitFor(() => expect(calls).toHaveLength(2));
    expect(calls[1].params.search).toBe('quarterly');
    expect(calls[1].params.start).toBe(0);
    await act(async () => calls[1].d.resolve({ data: ['search result'], hasMore: true, total: 2 }));
    expect(result.current.items).toEqual(['search result']);
    expect(result.current.error).toBeNull();

    act(() => result.current.setFilter('status', 'Failed'));
    await waitFor(() => expect(calls).toHaveLength(3));
    expect(calls[2].params.search).toBe('quarterly');
    expect(calls[2].params.status).toBe('Failed');
    expect(calls[2].params.start).toBe(0);
    await act(async () => calls[2].d.resolve({ data: ['filtered result'], hasMore: false, total: 1 }));
    expect(result.current.items).toEqual(['filtered result']);
  });
});
