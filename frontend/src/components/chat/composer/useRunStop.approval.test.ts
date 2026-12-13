// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest';
import { renderHook } from '@testing-library/react';
import type { ToolConfirmation } from '@/services/toolConfirmation/toolConfirmationApi';
import { hasPendingApproval } from './awaitingApproval';
import { useRunStop } from './useRunStop';

vi.mock('@/services/chatApi', () => ({ getAgentRunStatus: vi.fn() }));
vi.mock('sonner', () => ({ toast: { error: vi.fn() } }));

const conf = (id: string, state: string) => ({ id, state }) as unknown as ToolConfirmation;
const stop = (over: Partial<Parameters<typeof useRunStop>[0]>) =>
  renderHook(() =>
    useRunStop({ isStreaming: false, pendingRunId: 'r1', hasDraft: false, abortControllerRef: { current: null }, setMessages: vi.fn(), ...over }),
  ).result.current.canStop;

describe('Stop while an approval is pending', () => {
  it('hides Stop while pending, for queued and streaming runs', () => {
    expect(stop({ awaitingApproval: true })).toBe(false);
    expect(stop({ awaitingApproval: true, isStreaming: true })).toBe(false);
  });
  it('shows Stop for a running run with no pending approval', () => {
    expect(stop({ awaitingApproval: false })).toBe(true);
    expect(stop({ isStreaming: true, pendingRunId: null })).toBe(true);
  });
  it('derives awaitingApproval: pending hides, approved keeps Stop', () => {
    expect(hasPendingApproval({ a: conf('a', 'pending') })).toBe(true);
    expect(hasPendingApproval({ a: conf('a', 'approved') })).toBe(false);
    expect(hasPendingApproval({ a: conf('a', 'pending') }, { a: { id: 'a', state: 'approved', outcome: null } })).toBe(false);
    expect(stop({ awaitingApproval: hasPendingApproval({ a: conf('a', 'approved') }) })).toBe(true);
  });
});
