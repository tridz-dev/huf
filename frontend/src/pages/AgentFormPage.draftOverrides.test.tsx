// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { RouterProvider, createMemoryRouter } from 'react-router-dom';
import type { ReactElement } from 'react';

const api = vi.hoisted(() => ({
  getAgentSection: vi.fn(),
  updateAgentSection: vi.fn(),
  updateAgentDesktopAccess: vi.fn(),
  createAgent: vi.fn(),
}));

vi.mock('@/services/agentApi', async (orig) => ({
  ...(await orig<typeof import('@/services/agentApi')>()),
  getAgentSection: api.getAgentSection,
  updateAgentSection: api.updateAgentSection,
  getAgentDesktopAccess: vi.fn().mockResolvedValue({}),
  updateAgentDesktopAccess: api.updateAgentDesktopAccess,
  createAgent: api.createAgent,
  duplicateAgent: vi.fn(),
  checkCacheableModels: vi.fn().mockResolvedValue({ supported: true, alternatives: [] }),
}));
vi.mock('@/services/providerApi', () => ({ getProviders: vi.fn().mockResolvedValue([]), getModels: vi.fn().mockResolvedValue([]), createProvider: vi.fn(), createModel: vi.fn() }));
vi.mock('@/services/toolApi', () => ({ getToolTypes: vi.fn().mockResolvedValue([]), getToolFunctionsByName: vi.fn().mockResolvedValue([{ name: 'fn_a' }, { name: 'fn_b' }]), getToolFunction: vi.fn(), updateToolFunction: vi.fn() }));
vi.mock('@/services/skillApi', () => ({ getSkillOptions: vi.fn().mockResolvedValue([]) }));
vi.mock('@/services/agentForm/agentFormApi', async (orig) => ({
  ...(await orig<typeof import('@/services/agentForm/agentFormApi')>()),
  getWorkspaceDefaultModel: vi.fn().mockRejectedValue(new Error('not deployed')),
}));
vi.mock('@/lib/frappe-sdk', () => ({ db: { getDocList: vi.fn().mockResolvedValue([]), getDoc: vi.fn() }, call: { get: vi.fn(), post: vi.fn() } }));
vi.mock('@/contexts/PermissionsContext', () => ({ usePermissions: () => ({ hufRole: 'Huf Admin', hasCapability: () => true }) }));
vi.mock('@/components/agent/knowledge/useAttachableSources', () => ({ useAttachableSources: () => ({ sources: [], loading: false }) }));
const tryPanel = vi.hoisted(() => ({ last: undefined as undefined | (() => unknown) }));
vi.mock('@/components/agent/try/AgentTryPanel', () => ({
  AgentTryPanel: ({ getDraftOverrides }: { getDraftOverrides: () => unknown }) => {
    tryPanel.last = getDraftOverrides;
    return <button type="button" data-testid="try-panel" onClick={() => { (window as unknown as { __ov: unknown }).__ov = getDraftOverrides(); }}>try</button>;
  },
}));
vi.mock('@/components/agent/delete/DeleteAgentFlow', () => ({ DeleteAgentFlow: () => null }));

import { AgentFormPage } from './AgentFormPage';

const doc = { name: 'support', modified: '2026-01-01 10:00:00', agent_name: 'support', instructions: 'Be helpful', provider: 'gem', model: 'flash',
  agent_modality: 'Both', prompt_mode: 'Local', disabled: 0, allow_chat: 1, owner: 'a@b.c', temperature: 0.4, top_p: 0.9 };

type Sections = Record<string, Record<string, unknown>>;
function setup(general: Record<string, unknown> = {}, extra: Sections = {}) {
  api.getAgentSection.mockImplementation(async (_id: string, section: string) => ({
    name: 'support', section, modified: doc.modified, values: section === 'general' ? { ...doc, ...general } : (extra[section] ?? {}),
  }));
  return render(<RouterProvider router={createMemoryRouter([{ path: '/agents/:id', element: <AgentFormPage /> }], { initialEntries: ['/agents/support'] })} />);
}
const overrides = async () => {
  await screen.findByTestId('try-panel');
  return tryPanel.last!() as Record<string, unknown>;
};

describe('AgentFormPage draft overrides sent by the Try panel', () => {
  beforeEach(() => {
    vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} });
    vi.clearAllMocks();
    api.updateAgentSection.mockImplementation(async (name: string, section: string) => ({ name, section, modified: '2026-01-01 10:05:00', values: {} }));
  });

  it('sends unsaved instructions edits without calling any save API', async () => {
    setup();
    fireEvent.change(await screen.findByDisplayValue('Be helpful'), { target: { value: 'Draft text' } });
    const o = await overrides();
    expect(o.instructions).toBe('Draft text');
    expect(o).toMatchObject({ provider: 'gem', model: 'flash', temperature: 0.4, top_p: 0.9 });
    expect(api.updateAgentSection).not.toHaveBeenCalled();
    expect(api.createAgent).not.toHaveBeenCalled();
  });

  it('omits instructions for a Template prompt_mode agent', async () => {
    setup({ prompt_mode: 'Template', agent_prompt: 'tpl' });
    await screen.findByRole('tab', { name: 'Setup' });
    expect(await overrides()).not.toHaveProperty('instructions');
  });

  it('turns empty provider and model into undefined so JSON drops them', async () => {
    setup({ provider: '', model: '' });
    await screen.findByRole('tab', { name: 'Setup' });
    const o = await overrides();
    expect(o.provider).toBeUndefined();
    expect(o.model).toBeUndefined();
    expect(JSON.parse(JSON.stringify(o))).not.toHaveProperty('provider');
  });

  it('maps saved tools, knowledge, MCP and skill rows into the override shape', async () => {
    setup({}, {
      tools: { agent_tool: [{ tool: 'fn_a' }, { tool: 'fn_b' }], agent_mcp_server: [{ mcp_server: 'm1', enabled: 0 }, { mcp_server: 'm2', enabled: 1 }, { mcp_server: 'm3' }] },
      knowledge: { agent_knowledge: [
        { name: 'k1', knowledge_source: 'KS1', enabled: 0, mode: 'Always', priority: 2, max_chunks: 3, token_budget: 100, description: null },
        { name: 'k2', knowledge_source: 'KS2', mode: 'Optional', description: 'd' },
      ] },
      skills: { agent_skill: [
        { name: 's1', skill: 'SK1', mode: 'Always', auto_load: 1, priority: 4, description: 'x' },
        { name: 's2', skill: 'SK2', auto_load: 0 },
      ] },
    });
    await waitFor(async () => expect(((await overrides()).agent_tool as string[]).length).toBe(2));
    const o = await overrides();
    expect(o.agent_tool).toEqual(['fn_a', 'fn_b']);
    expect(o.agent_knowledge).toEqual([
      { knowledge_source: 'KS1', enabled: 0, mode: 'Always', priority: 2, max_chunks: 3, token_budget: 100, description: '' },
      { knowledge_source: 'KS2', enabled: 1, mode: 'Optional', priority: 0, max_chunks: 5, token_budget: 2000, description: 'd' },
    ]);
    expect(o.agent_mcp_server).toEqual([
      { mcp_server: 'm1', enabled: 0 }, { mcp_server: 'm2', enabled: 1 }, { mcp_server: 'm3', enabled: 0 },
    ]);
    expect(o.agent_skill).toEqual([
      { skill: 'SK1', mode: 'Always', auto_load: 1, priority: 4, description: 'x' },
      { skill: 'SK2', mode: 'Optional', auto_load: 0, priority: 0, description: '' },
    ]);
  });

  it('sends empty lists (not omitted) when the agent has no abilities, so they override saved rows', async () => {
    setup();
    await screen.findByRole('tab', { name: 'Setup' });
    const o = await overrides();
    expect(o).toMatchObject({ agent_tool: [], agent_knowledge: [], agent_mcp_server: [], agent_skill: [] });
  });
});
