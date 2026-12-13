// @vitest-environment node
import { describe, expect, it, vi } from 'vitest';

vi.mock('@/services/chatApi', () => ({ getAgentRunStatus: vi.fn() }));

import { RUN_STILL_RUNNING_AFTER_MS, msUntilStillRunning } from './useRunStatusPolling';

describe('msUntilStillRunning (B-09 follow-up)', () => {
  it('is 10 minutes for a run that just started', () => {
    expect(RUN_STILL_RUNNING_AFTER_MS).toBe(600_000);
    expect(msUntilStillRunning(1_000, 1_000)).toBe(600_000);
  });
  it('counts down and never goes negative', () => {
    expect(msUntilStillRunning(0, 599_000)).toBe(1_000);
    expect(msUntilStillRunning(0, 900_000)).toBe(0);
  });
});
