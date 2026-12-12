// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { emptyPlaygroundConfig, type PlaygroundConfig } from './types';

const mocks = vi.hoisted(() => ({
  runAgentSync: vi.fn(),
  runPromptSync: vi.fn(),
  getDoc: vi.fn(),
}));

vi.mock('@/services/consoleApi', () => ({
  runAgentSync: mocks.runAgentSync,
  runPromptSync: mocks.runPromptSync,
}));
vi.mock('@/lib/frappe-sdk', () => ({ db: { getDoc: mocks.getDoc } }));

import { executeRun } from './runExecutor';

const cfg = (over: Partial<PlaygroundConfig> = {}): PlaygroundConfig => ({
  ...emptyPlaygroundConfig(),
  provider: 'prov-a',
  model: 'mod-a',
  prompt: '  hello  ',
  ...over,
});

const agentCfg = (over: Partial<PlaygroundConfig> = {}) => cfg({ agentName: 'AG-1', ...over });

let clock: number;

beforeEach(() => {
  vi.resetAllMocks();
  clock = 1000;
  vi.spyOn(performance, 'now').mockImplementation(() => clock);
});

describe('executeRun: agent path', () => {
  it('calls runAgentSync (not runPromptSync) with the trimmed prompt', async () => {
    mocks.runAgentSync.mockResolvedValue({ success: true, response: 'ok' });

    await executeRun(agentCfg());

    expect(mocks.runAgentSync).toHaveBeenCalledWith({
      agent_name: 'AG-1',
      prompt: 'hello',
      provider: 'prov-a',
      model: 'mod-a',
      now: true,
    });
    expect(mocks.runPromptSync).not.toHaveBeenCalled();
  });

  it('skips the Agent Run lookup when no agent_run_id is returned', async () => {
    mocks.runAgentSync.mockResolvedValue({ success: true, response: 'ok' });

    const outcome = await executeRun(agentCfg());

    expect(mocks.getDoc).not.toHaveBeenCalled();
    expect(outcome.agentRunId).toBeUndefined();
  });

  it('maps latency, tokens and cost from the Agent Run doc', async () => {
    mocks.runAgentSync.mockImplementation(async () => {
      clock += 50;
      return { success: true, response: 'ok', agent_run_id: 'AR-1' };
    });
    mocks.getDoc.mockResolvedValue({
      input_tokens: 11,
      output_tokens: 22,
      cost: 0.0042,
      start_time: '2026-12-12T10:00:00Z',
      end_time: '2026-12-12T10:00:02.500Z',
    });

    const outcome = await executeRun(agentCfg());

    expect(mocks.getDoc).toHaveBeenCalledWith(expect.any(String), 'AR-1');
    expect(outcome).toMatchObject({
      success: true,
      latencyMs: 2500,
      inputTokens: 11,
      outputTokens: 22,
      cost: 0.0042,
      model: 'mod-a',
      agentRunId: 'AR-1',
    });
  });

  it('keeps the client latency when the Agent Run timestamps are inverted', async () => {
    mocks.runAgentSync.mockImplementation(async () => {
      clock += 80;
      return { success: true, agent_run_id: 'AR-2' };
    });
    mocks.getDoc.mockResolvedValue({
      start_time: '2026-12-12T10:00:05Z',
      end_time: '2026-12-12T10:00:00Z',
    });

    const outcome = await executeRun(agentCfg());

    expect(outcome.latencyMs).toBe(80);
  });

  it('still succeeds with undefined telemetry when the Agent Run fetch fails', async () => {
    mocks.runAgentSync.mockImplementation(async () => {
      clock += 120;
      return { success: true, response: 'done', agent_run_id: 'AR-3' };
    });
    mocks.getDoc.mockRejectedValue(new Error('network down'));

    const outcome = await executeRun(agentCfg());

    expect(outcome.success).toBe(true);
    expect(outcome.response).toBe('done');
    expect(outcome.latencyMs).toBe(120);
    expect(outcome.inputTokens).toBeUndefined();
    expect(outcome.outputTokens).toBeUndefined();
    expect(outcome.cost).toBeUndefined();
  });

  it('returns success false with the service error and falls back to config.model', async () => {
    mocks.runAgentSync.mockResolvedValue({ success: false, error: 'agent disabled' });

    const outcome = await executeRun(agentCfg({ model: 'mod-fallback' }));

    expect(outcome.success).toBe(false);
    expect(outcome.error).toBe('agent disabled');
    expect(outcome.model).toBe('mod-fallback');
  });

  it('propagates a rejected runAgentSync call to the caller', async () => {
    mocks.runAgentSync.mockRejectedValue(new Error('500 from server'));

    await expect(executeRun(agentCfg())).rejects.toThrow('500 from server');
  });
});

describe('executeRun: direct path', () => {
  it('parses temperature and max tokens into numbers', async () => {
    mocks.runPromptSync.mockResolvedValue({ success: true, response: 'r' });

    await executeRun(cfg({ temperature: '0.7', maxTokens: '256' }));

    expect(mocks.runPromptSync).toHaveBeenCalledWith({
      provider: 'prov-a',
      model: 'mod-a',
      prompt: 'hello',
      temperature: 0.7,
      maxTokens: 256,
    });
  });

  it('omits blank and non-numeric temperature / max tokens', async () => {
    mocks.runPromptSync.mockResolvedValue({ success: true });

    await executeRun(cfg({ temperature: '', maxTokens: 'abc' }));

    const params = mocks.runPromptSync.mock.calls[0][0];
    expect(params.temperature).toBeUndefined();
    expect(params.maxTokens).toBeUndefined();
  });

  it('treats whitespace-only and non-finite numeric input as unset', async () => {
    mocks.runPromptSync.mockResolvedValue({ success: true });

    await executeRun(cfg({ temperature: '   ', maxTokens: 'Infinity' }));

    const params = mocks.runPromptSync.mock.calls[0][0];
    expect(params.temperature).toBeUndefined();
    expect(params.maxTokens).toBeUndefined();
  });

  it('maps latency, tokens and cost from the endpoint response', async () => {
    mocks.runPromptSync.mockResolvedValue({
      success: true,
      response: 'r',
      latency_ms: 430,
      input_tokens: 5,
      output_tokens: 9,
      cost: 0.001,
      model: 'mod-server',
    });

    const outcome = await executeRun(cfg());

    expect(mocks.getDoc).not.toHaveBeenCalled();
    expect(outcome).toMatchObject({
      latencyMs: 430,
      inputTokens: 5,
      outputTokens: 9,
      cost: 0.001,
      model: 'mod-server',
    });
  });

  it('falls back to client latency and undefined token fields when telemetry is missing', async () => {
    mocks.runPromptSync.mockImplementation(async () => {
      clock += 300;
      return { success: true, response: 'r' };
    });

    const outcome = await executeRun(cfg());

    expect(outcome.latencyMs).toBe(300);
    expect(outcome.inputTokens).toBeUndefined();
    expect(outcome.outputTokens).toBeUndefined();
    expect(outcome.cost).toBeUndefined();
    expect(outcome.model).toBe('mod-a');
  });

  it('returns success false and keeps the error message', async () => {
    mocks.runPromptSync.mockResolvedValue({ success: false, error: 'quota exceeded' });

    const outcome = await executeRun(cfg());

    expect(outcome.success).toBe(false);
    expect(outcome.error).toBe('quota exceeded');
    expect(outcome.response).toBeUndefined();
  });

  it('propagates a rejected runPromptSync call to the caller', async () => {
    mocks.runPromptSync.mockRejectedValue(new Error('timeout'));

    await expect(executeRun(cfg())).rejects.toThrow('timeout');
  });
});
