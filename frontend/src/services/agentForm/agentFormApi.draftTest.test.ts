import { beforeEach, describe, expect, it, vi } from 'vitest';
import { isEndpointUnavailable, runAgentDraftTest } from './agentFormApi';

const { post } = vi.hoisted(() => ({ post: vi.fn() }));
vi.mock('@/lib/frappe-sdk', () => ({ db: {}, call: { get: vi.fn(), post } }));

const EP = 'huf.ai.agent.agent_form_api.run_agent_draft_test';
beforeEach(() => { post.mockReset(); post.mockResolvedValue({ message: { success: true } }); });

describe('runAgentDraftTest payload', () => {
  it('omits approved_calls when there are none and defaults overrides to {}', async () => {
    await runAgentDraftTest('A', 'hi');
    expect(post).toHaveBeenCalledWith(EP, { agent_name: 'A', prompt: 'hi', draft_overrides: '{}' });
  });
  it('sends grants as a JSON string', async () => {
    await runAgentDraftTest('A', 'hi', {}, [{ tool: 't', grant_key: 'g', nonce: 'n' }]);
    expect(post.mock.calls[0][1].approved_calls).toBe('[{"tool":"t","grant_key":"g","nonce":"n"}]');
  });
  it('keeps empty lists (they override saved rows) and drops undefined scalars', async () => {
    await runAgentDraftTest('A', 'hi', { agent_tool: [], agent_knowledge: [], agent_mcp_server: [], agent_skill: [], provider: undefined, temperature: 0 });
    expect(JSON.parse(post.mock.calls[0][1].draft_overrides)).toEqual({ agent_tool: [], agent_knowledge: [], agent_mcp_server: [], agent_skill: [], temperature: 0 });
  });
  it('is deterministic for seeded random overrides', async () => {
    let s = 42;
    const rnd = () => { s = (s + 0x6d2b79f5) | 0; let t = Math.imul(s ^ (s >>> 15), 1 | s); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
    for (let i = 0; i < 20; i++) {
      const o = { temperature: Math.round(rnd() * 100) / 100, top_p: Math.round(rnd() * 100) / 100, agent_tool: Array.from({ length: Math.floor(rnd() * 4) }, (_, k) => `t${k}`) };
      await runAgentDraftTest('A', 'p', o);
      expect(JSON.parse(post.mock.calls[i][1].draft_overrides)).toEqual(o);
    }
  });
});

describe('isEndpointUnavailable mapping', () => {
  it.each([
    [{ httpStatus: 404 }], [{ status: 404 }], [{ response: { status: 404 } }],
    [{ exception: 'AttributeError: module has no attribute run_agent_draft_test' }],
    [{ message: 'function is not whitelisted' }],
    [{ exc_type: 'ImportError' }],
  ])('maps %j to unavailable', async (err) => {
    post.mockRejectedValueOnce(err);
    await expect(runAgentDraftTest('A', 'hi')).rejects.toSatisfy(isEndpointUnavailable);
  });
  it.each([[{ httpStatus: 429 }], [{ httpStatus: 500, message: 'boom' }], [null]])('passes %j through', async (err) => {
    post.mockRejectedValueOnce(err);
    await expect(runAgentDraftTest('A', 'hi')).rejects.not.toSatisfy(isEndpointUnavailable);
  });
  it('isEndpointUnavailable is false for plain values', () => {
    expect(isEndpointUnavailable(undefined)).toBe(false);
    expect(isEndpointUnavailable('404')).toBe(false);
  });
});
