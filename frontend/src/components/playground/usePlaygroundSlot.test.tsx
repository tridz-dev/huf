// @vitest-environment jsdom
import { act, renderHook } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { emptyPlaygroundConfig, type PlaygroundConfig } from './types';

const toast = vi.hoisted(() => ({ error: vi.fn(), info: vi.fn(), success: vi.fn() }));
vi.mock('sonner', () => ({ toast }));
vi.mock('./runExecutor', () => ({ executeRun: vi.fn() }));
vi.mock('@/services/consoleApi', () => ({ evaluateRun: vi.fn(), generatePrompt: vi.fn() }));

import { evaluateRun, generatePrompt } from '@/services/consoleApi';
import { executeRun } from './runExecutor';
import { usePlaygroundSlot } from './usePlaygroundSlot';

const cfg = (over: Partial<PlaygroundConfig> = {}): PlaygroundConfig => ({
  ...emptyPlaygroundConfig(),
  provider: 'p',
  model: 'm',
  prompt: 'hello',
  ...over,
});

function setup(config = cfg()) {
  const onChange = vi.fn();
  const record = vi.fn();
  const hook = renderHook(() => usePlaygroundSlot(config, onChange, record));
  return { ...hook, onChange, record };
}

beforeEach(() => {
  vi.resetAllMocks();
  window.confirm = vi.fn(() => true);
});

describe('usePlaygroundSlot.run', () => {
  it('refuses an empty prompt without calling the executor', async () => {
    const { result } = setup(cfg({ prompt: '   ' }));
    await act(() => result.current.run());
    expect(toast.error).toHaveBeenCalledWith('Prompt is required');
    expect(executeRun).not.toHaveBeenCalled();
  });

  it.each([{ provider: '' }, { model: '' }])('requires provider and model (%o)', async (over) => {
    const { result } = setup(cfg(over));
    await act(() => result.current.run());
    expect(toast.error).toHaveBeenCalledWith('Provider and model are required');
    expect(executeRun).not.toHaveBeenCalled();
  });

  it('stores the outcome and records the run', async () => {
    vi.mocked(executeRun).mockResolvedValue({ success: true, response: 'hi' });
    const { result, record } = setup();
    await act(() => result.current.run());
    expect(result.current.state.result?.response).toBe('hi');
    expect(result.current.state.running).toBe(false);
    expect(record).toHaveBeenCalledTimes(1);
    expect(evaluateRun).not.toHaveBeenCalled();
  });

  it('turns an executor exception into a failed outcome and still records it', async () => {
    vi.mocked(executeRun).mockRejectedValue(new Error('boom'));
    const { result, record } = setup();
    await act(() => result.current.run());
    expect(result.current.state.result?.success).toBe(false);
    expect(result.current.state.result?.error).toBeTruthy();
    expect(record).toHaveBeenCalledTimes(1);
  });

  it('auto-evaluates only with criteria and a response', async () => {
    vi.mocked(executeRun).mockResolvedValue({ success: true, response: 'out' });
    vi.mocked(evaluateRun).mockResolvedValue({ score: 4 } as never);
    const { result } = setup(cfg({ evaluationCriteria: ' be nice ' }));
    await act(() => result.current.run());
    expect(evaluateRun).toHaveBeenCalledWith({ response: 'out', criteria: 'be nice', provider: 'p', model: 'm' });
    expect(result.current.state.evaluation).toEqual({ score: 4 });
    expect(result.current.state.evaluating).toBe(false);
  });

  it('does not evaluate a failed run that has no response', async () => {
    vi.mocked(executeRun).mockResolvedValue({ success: false, error: 'x' });
    const { result } = setup(cfg({ evaluationCriteria: 'c' }));
    await act(() => result.current.run());
    expect(evaluateRun).not.toHaveBeenCalled();
  });

  it('an evaluation failure keeps the result and clears the evaluating flag', async () => {
    vi.mocked(executeRun).mockResolvedValue({ success: true, response: 'out' });
    vi.mocked(evaluateRun).mockRejectedValue(new Error('eval down'));
    const { result } = setup(cfg({ evaluationCriteria: 'c' }));
    await act(() => result.current.run());
    expect(result.current.state.result?.response).toBe('out');
    expect(result.current.state.evaluating).toBe(false);
    expect(result.current.state.evaluation).toBeNull();
  });

  // BUG R2#F10: a second run() while one is in flight is not guarded (header Run + column Run).
  it.fails('ignores a re-entrant run while one is in flight', async () => {
    vi.mocked(executeRun).mockImplementation(
      () => new Promise((resolve) => setTimeout(() => resolve({ success: true, response: 'x' }), 5)),
    );
    const { result } = setup();
    await act(async () => {
      await Promise.all([result.current.run(), result.current.run()]);
    });
    expect(executeRun).toHaveBeenCalledTimes(1);
  });
});

describe('usePlaygroundSlot.draft', () => {
  it('needs a description first', async () => {
    const { result } = setup(cfg({ prompt: '' }));
    await act(() => result.current.draft());
    expect(toast.info).toHaveBeenCalled();
    expect(generatePrompt).not.toHaveBeenCalled();
  });

  it('does nothing when the user declines the replace confirmation', async () => {
    window.confirm = vi.fn(() => false);
    const { result } = setup();
    await act(() => result.current.draft());
    expect(generatePrompt).not.toHaveBeenCalled();
  });

  it('replaces the prompt with the generated draft', async () => {
    vi.mocked(generatePrompt).mockResolvedValue({ prompt: 'DRAFT' } as never);
    const { result, onChange } = setup();
    await act(() => result.current.draft());
    expect(generatePrompt).toHaveBeenCalledWith({ description: 'hello' });
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ prompt: 'DRAFT', provider: 'p' }));
    expect(result.current.state.generating).toBe(false);
  });

  it('keeps the prompt and clears generating when generation fails', async () => {
    vi.mocked(generatePrompt).mockRejectedValue(new Error('x'));
    const { result, onChange } = setup();
    await act(() => result.current.draft());
    expect(onChange).not.toHaveBeenCalled();
    expect(result.current.state.generating).toBe(false);
  });
});
