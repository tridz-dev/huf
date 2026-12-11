// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { AgentDecisionBindings, AGENT_DECISION_SURFACES } from './AgentDecisionBindings';
import { RunDecisionsSection } from './RunDecisionsSection';
import type { AgentDecisionBindingRow } from './DecisionBindingControl';

const api = vi.hoisted(() => ({ getBindingStats: vi.fn(), listDecisionCalls: vi.fn() }));
vi.mock('@/services/decision/decisionApi', async (orig) => ({
  ...(await orig<typeof import('@/services/decision/decisionApi')>()),
  getBindingStats: api.getBindingStats,
  listDecisionCalls: api.listDecisionCalls,
}));
vi.mock('@/lib/frappe-sdk', async (orig) => ({
  ...(await orig<typeof import('@/lib/frappe-sdk')>()),
  db: { getDocList: vi.fn().mockResolvedValue([{ name: 'triage' }]) },
}));
vi.mock('@/contexts/PermissionsContext', () => ({ usePermissions: () => ({ hasCapability: () => true }) }));
vi.mock('@/components/decision/RuntimeDisabledBanner', () => ({ RuntimeDisabledBanner: () => null }));

describe('AgentDecisionBindings', () => {
  it('offers a control for every agent surface and Agent Routing on the hub', () => {
    api.getBindingStats.mockResolvedValue({ bindings: [] });
    expect(AGENT_DECISION_SURFACES).toContain('Agent Tool');
    render(<AgentDecisionBindings agentName="Hub Orchestrator" bindings={[]} onChange={vi.fn()} />);
    for (const surface of [...AGENT_DECISION_SURFACES, 'Agent Routing']) {
      expect(screen.getAllByText(surface, { selector: 'h4' }).length).toBeGreaterThan(0);
    }
  });

  it('keeps several Agent Tool policies and toggles expose_as_tool on one row', async () => {
    api.getBindingStats.mockResolvedValue({ bindings: [] });
    const onChange = vi.fn();
    const rows: AgentDecisionBindingRow[] = [
      { surface: 'Agent Tool', policy: 'triage', mode: 'Enforce', enabled: 1 },
      { surface: 'Agent Tool', policy: 'refund', mode: 'Shadow', enabled: 1 },
    ];
    render(<AgentDecisionBindings agentName="A" bindings={rows} onChange={onChange} />);
    // two bound rows plus one empty row to add another
    expect(screen.getAllByText('Agent Tool', { selector: 'h4' })).toHaveLength(2);
    expect(screen.getByText('Agent Tool (add another policy)', { selector: 'h4' })).toBeInTheDocument();
    expect(screen.getAllByText(/no separate Advise mode/).length).toBeGreaterThan(0);
    await userEvent.click(screen.getAllByRole('switch', { name: 'Expose as its own tool' })[0]);
    const next = onChange.mock.calls[0][0] as AgentDecisionBindingRow[];
    expect(next.filter((r) => r.surface === 'Agent Tool')).toHaveLength(2);
    expect(next.find((r) => r.policy === 'triage')?.expose_as_tool).toBe(1);
  });
});

describe('RunDecisionsSection', () => {
  it('lists surface, mode and outcome for each decision of a run', async () => {
    api.listDecisionCalls.mockResolvedValue({
      rows: [{ name: 'DC-1', policy: 'triage', surface: 'Agent Tool', mode: 'Enforce', status: 'success', latency_ms: 80, cost: 0.0001 }],
      total: 1, limit_start: 0, limit_page_length: 100,
    });
    render(<MemoryRouter><RunDecisionsSection agentRunName="RUN-1" /></MemoryRouter>);
    expect(await screen.findByText('Agent Tool')).toBeTruthy();
    expect(screen.getByText('Enforce')).toBeTruthy();
    expect(screen.getByText('Answered')).toBeTruthy();
    expect(api.listDecisionCalls).toHaveBeenCalledWith(expect.objectContaining({ filters: { agent_run: 'RUN-1' } }));
  });

  it('names mode buttons as a pressed group and shows no invented cost', async () => {
    api.getBindingStats.mockResolvedValue({
      bindings: [{ surface: 'Tool Selection', policy: 'triage', stats: { calls: 5, fallback_rate: 0, advise_followed_rate: null, shadow_agreement: null } }],
    });
    const rows: AgentDecisionBindingRow[] = [{ surface: 'Tool Selection', policy: 'triage', mode: 'Shadow', enabled: 1 }];
    render(<AgentDecisionBindings agentName="A" bindings={rows} onChange={vi.fn()} />);
    const shadow = (await screen.findAllByRole('button', { name: 'Shadow' }))[0];
    expect(shadow).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getAllByRole('group', { name: 'Mode' }).length).toBeGreaterThan(0);
    expect(document.body.textContent).not.toContain('$0.00');
  });
});
