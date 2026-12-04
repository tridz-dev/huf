// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render } from '@testing-library/react';

const handlers = new Map<string, (e: unknown) => void>();
const socket = {
  on: vi.fn((n: string, h: (e: unknown) => void) => { handlers.set(n, h); }),
  off: vi.fn((n: string) => { handlers.delete(n); }),
};
vi.mock('@/contexts/SocketContext', () => ({ useSocket: () => socket }));

import { APPROVAL_REQUESTED_EVENT, useApprovalRealtime } from './useApprovalRealtime';

function Probe({ onEvent }: { onEvent: () => unknown }) {
  useApprovalRealtime(onEvent);
  return null;
}

afterEach(() => { cleanup(); handlers.clear(); vi.clearAllMocks(); });

describe('useApprovalRealtime', () => {
  it('runs the callback when the approval event arrives', () => {
    const onEvent = vi.fn();
    render(<Probe onEvent={onEvent} />);
    handlers.get(APPROVAL_REQUESTED_EVENT)?.({ type: 'approval-requested' });
    expect(onEvent).toHaveBeenCalledTimes(1);
  });

  it('uses the latest callback and survives a rejecting refetch', () => {
    const first = vi.fn();
    const second = vi.fn().mockRejectedValue(new Error('x'));
    const { rerender } = render(<Probe onEvent={first} />);
    rerender(<Probe onEvent={second} />);
    handlers.get(APPROVAL_REQUESTED_EVENT)?.({});
    expect(first).not.toHaveBeenCalled();
    expect(second).toHaveBeenCalledTimes(1);
  });

  it('unsubscribes on unmount', () => {
    const { unmount } = render(<Probe onEvent={vi.fn()} />);
    expect(socket.on).toHaveBeenCalledWith(APPROVAL_REQUESTED_EVENT, expect.any(Function));
    unmount();
    expect(socket.off).toHaveBeenCalledWith(APPROVAL_REQUESTED_EVENT, expect.any(Function));
    expect(handlers.size).toBe(0);
  });
});
