// @vitest-environment jsdom
import { renderHook, waitFor } from '@testing-library/react';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { useDecisionCapabilities } from './useDecisionCapabilities';

const api = vi.hoisted(() => ({ getDecisionCapabilities: vi.fn() }));
vi.mock('@/services/decision/decisionApi', () => api);
vi.mock('@/contexts/PermissionsContext', () => ({
  usePermissions: () => ({ hasCapability: (c: string) => c === 'decision.run' }),
}));

const info = (over: Record<string, unknown>) => ({
  user: 'u',
  capabilities: {},
  can_run: true,
  can_author: false,
  can_admin: false,
  runtime_enabled: true,
  ...over,
});

describe('useDecisionCapabilities', () => {
  beforeEach(() => { api.getDecisionCapabilities.mockReset(); });

  it('author is not admin', async () => {
    api.getDecisionCapabilities.mockResolvedValue(info({ can_author: true }));
    const { result } = renderHook(() => useDecisionCapabilities());
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current).toMatchObject({ canRun: true, canAuthor: true, canAdmin: false, runtimeEnabled: true });
  });

  it('admin with runtime off', async () => {
    api.getDecisionCapabilities.mockResolvedValue(info({ can_author: true, can_admin: true, runtime_enabled: false }));
    const { result } = renderHook(() => useDecisionCapabilities());
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.canAdmin).toBe(true);
    expect(result.current.runtimeEnabled).toBe(false);
  });

  it('uses session capabilities until the server answers', () => {
    api.getDecisionCapabilities.mockReturnValue(new Promise(() => {}));
    const { result } = renderHook(() => useDecisionCapabilities());
    expect(result.current).toMatchObject({ loading: true, canRun: true, canAuthor: false, canAdmin: false, runtimeEnabled: null });
  });
});
