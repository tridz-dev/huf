import { describe, expect, it, vi } from 'vitest';
import type { MessageType } from '../types';
vi.mock('@/lib/frappe-sdk', () => ({ db: { getDocList: vi.fn() } }));

import { FAILED_RUN_FALLBACK_ERROR, withFailedRuns, type FailedRun } from './failedRuns';

const msg = (key: string, from: 'user' | 'assistant', content: string, extra: Partial<MessageType> = {}): MessageType => ({
  key,
  from,
  versions: [{ id: key, content }],
  ...extra,
});
const run = (name: string, prompt: string | null, error: string | null, second = 1): FailedRun => ({
  name,
  prompt,
  creation: `2026-01-01 10:00:${String(second).padStart(2, '0')}.000000`,
  error_message: error,
});

describe('withFailedRuns (U-23 / B-18)', () => {
  it('adds an error row after the user message of a run that failed with no reply', () => {
    const out = withFailedRuns([msg('m1', 'user', 'write the report')], [run('r1', 'write the report', 'provider exploded')]);
    expect(out).toHaveLength(2);
    expect(out[1]).toMatchObject({ from: 'assistant', runStatus: 'Failed', error: 'provider exploded', agentRunId: 'r1' });
  });

  it('links by agent run id and keeps a partial reply before the error row', () => {
    const loaded = [msg('m1', 'user', 'hi', { agentRunId: 'r1' }), msg('m2', 'assistant', 'partial', { agentRunId: 'r1' })];
    const out = withFailedRuns(loaded, [run('r1', 'hi', 'boom')]);
    expect(out.map((m) => m.key)).toEqual(['m1', 'm2', 'failed-r1']);
  });

  it('is idempotent and falls back to a generic message when the run has no error text', () => {
    const once = withFailedRuns([msg('m1', 'user', 'go')], [run('r1', 'go', null)]);
    expect(once[1].error).toBe(FAILED_RUN_FALLBACK_ERROR);
    expect(withFailedRuns(once, [run('r1', 'go', null)])).toEqual(once);
  });

  it('does not duplicate a failure a live bubble already shows', () => {
    const live = [msg('m1', 'user', 'go', { agentRunId: 'r1' }), msg('r1', 'assistant', '', { agentRunId: 'r1', error: 'live', runStatus: 'Failed' })];
    expect(withFailedRuns(live, [run('r1', 'go', 'live')])).toHaveLength(2);
  });

  it('skips runs whose prompt matches no loaded message, and silent triggers', () => {
    const loaded = [msg('m1', 'user', 'other')];
    expect(withFailedRuns(loaded, [run('r1', 'nope', 'x'), run('r2', '[SILENT_TRIGGER] x', 'x')])).toEqual(loaded);
  });
});
