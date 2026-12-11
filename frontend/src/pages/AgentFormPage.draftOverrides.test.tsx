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
vi.mock('@/services/toolApi', () => ({ getToolTypes: vi.fn().mockResolvedValue([]), getToolFunctionsByName: vi.fn().mockResolvedValue([]), getToolFunction: vi.fn(), updateToolFunction: vi.fn() }));
vi.mock('@/services/skillApi', () => ({ getSkillOptions: vi.fn().mockResolvedValue([]) }));
vi.mock('@/services/agentForm/agentFormApi', async (orig) => ({
  ...(await orig<typeof import('@/services/agentForm/agentFormApi')>()),
  getWorkspaceDefaultModel: vi.fn().mockRejectedValue(new Error('not deployed')),
}));
vi.mock('@/lib/frappe-sdk', () => ({ db: { getDocList: vi.fn().mockResolvedValue([]), getDoc: vi.fn() }, call: { get: vi.fn(), post: vi.fn() } }));
vi.mock('@/contexts/PermissionsContext', () => ({ usePermissions: () => ({ hufRole: 'Huf Admin', hasCapability: () => true }) }));
vi.mock('@/components/agent/knowledge/useAttachableSources', () => ({ useAttachableSources: () => ({ sources: [], loading: false }) }));
vi.mock('@/components/agent/try/AgentTryPanel', () => ({
  AgentTryPanel: ({ getDraftOverrides }: { getDraftOverrides: () => unknown }) => (
    <pre data-testid="overrides">{JSON.stringify(getDraftOverrides())}</pre>
  ),
}));
vi.mock('@/components/agent/form/useAgentAbilities', async (orig) => {
  const real = await orig<typeof import('@/components/agent/form/useAgentAbilities')>();
  return {
    useAgentAbilities: (o: Parameters<typeof real.useAgentAbilities>[0]) => ({
      ...real.useAgentAbilities(o),
      tools: [], knowledge: [{ knowledge_source: 'KS-1', enabled: 0, mode: 'Mandatory' }],
      mcp: [{ mcp_server: 'MCP-1', enabled: 1 }],
      skills: [{ skill: 'SK-1', mode: 'Mandatory', auto_load: 1 }],
    }),
  };
});
vi.mock('@/components/agent/delete/DeleteAgentFlow', () => ({ DeleteAgentFlow: () => null }));

import { AgentFormPage } from './AgentFormPage';

const doc = { name: 'support', modified: '2026-01-01 10:00:00', agent_name: 'support', instructions: 'Be helpful', provider: 'gem', model: 'flash',
  agent_modality: 'Both', prompt_mode: 'Local', disabled: 0, allow_chat: 1, owner: 'a@b.c' };

describe('AgentFormPage draft overrides', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.getAgentSection.mockImplementation(async (_id: string, section: string) => ({ name: 'support', section, modified: doc.modified, values: section === 'general' ? doc : {} }));
  });

  it('hands the Try panel the in-form knowledge, MCP and skill rows (not the saved ones)', async () => {
    render(<RouterProvider router={createMemoryRouter([{ path: '/agents/:id', element: <AgentFormPage /> }], { initialEntries: ['/agents/support'] })} />);
    const o = JSON.parse((await screen.findByTestId('overrides')).textContent ?? '{}');
    expect(o.agent_knowledge).toEqual([expect.objectContaining({ knowledge_source: 'KS-1', enabled: 0, mode: 'Mandatory' })]);
    expect(o.agent_mcp_server).toEqual([{ mcp_server: 'MCP-1', enabled: 1 }]);
    expect(o.agent_skill).toEqual([expect.objectContaining({ skill: 'SK-1', mode: 'Mandatory', auto_load: 1 })]);
    expect(o.instructions).toBe('Be helpful');
  });
});
