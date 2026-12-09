// @vitest-environment jsdom
import { cleanup, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('@/contexts/FlowContext', async () => (await import('../__tests__/formTestKit')).contextMock());
vi.mock('@/hooks/flow/useFlowPermissions', async () => (await import('../__tests__/formTestKit')).permissionsMock());
vi.mock('@/lib/frappe-sdk', () => ({
  db: {
    getDocList: vi.fn().mockResolvedValue([{ name: 'route-ticket', policy_name: 'Route ticket' }]),
    getDoc: vi.fn().mockResolvedValue({
      definition_json: JSON.stringify({ policy_id: 'route-ticket', state_bindings: [{ name: 'ticket', path: '$.ticket' }], questions: [{ id: 'q1', kind: 'select', instructions: '', options: [{ id: 'billing', description: 'Money' }, { id: 'tech', description: '' }] }] }),
    }),
  },
  call: { post: vi.fn() },
}));

import { DecisionRouterConfigForm, sampleFromBindings } from './DecisionRouterConfigForm';
import { flow, latest, renderForm, updateEdges } from '../__tests__/formTestKit';

globalThis.ResizeObserver ??= class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver;
Element.prototype.scrollIntoView ??= () => {};
afterEach(cleanup);

describe('DecisionRouterConfigForm', () => {
  beforeEach(() => {
    updateEdges.mockClear();
    flow.edges.length = 0;
  });

  it('shows a branch row per policy choice and lists the bindings without changing the flow on open', async () => {
    renderForm(DecisionRouterConfigForm, { type: 'router-decision', decision: { policy: 'route-ticket', state_bindings: [] } });
    expect(await screen.findByTestId('decision-branch-billing')).toBeTruthy();
    expect(screen.getByTestId('decision-branch-tech')).toBeTruthy();
    expect(await screen.findByLabelText('Source of ticket')).toBeTruthy();
    expect(latest.decision).toEqual({ policy: 'route-ticket', state_bindings: [] });
  });

  it('does not rewrite a binding saved without a policy path when the panel opens', async () => {
    renderForm(DecisionRouterConfigForm, { type: 'router-decision', decision: { policy: 'route-ticket', state_bindings: [{ name: 'ticket', path: 'webhook.body' }] } });
    expect(await screen.findByTestId('decision-branch-billing')).toBeTruthy();
    expect(latest.decision).toEqual({ policy: 'route-ticket', state_bindings: [{ name: 'ticket', path: 'webhook.body' }] });
  });

  it('prefills the try-it sample in the shape the policy reads', async () => {
    renderForm(DecisionRouterConfigForm, { type: 'router-decision', decision: { policy: 'route-ticket', state_bindings: [{ name: 'ticket', path: 'webhook.body' }] } });
    await screen.findByTestId('decision-branch-billing');
    await waitFor(() => expect((screen.getByLabelText('Try it with sample data') as HTMLTextAreaElement).value).toContain('"ticket"'));
    expect(sampleFromBindings(['ticket.subject', '$.ticket.body'])).toBe(JSON.stringify({ ticket: { subject: 'example text', body: 'example text' } }, null, 2));
  });

  it('lists what is missing until every answer has a path', async () => {
    renderForm(DecisionRouterConfigForm, { type: 'router-decision', decision: { policy: 'route-ticket', state_bindings: [{ name: 'ticket', path: '$.ticket' }] } });
    const problems = await screen.findByTestId('decision-problems');
    expect(problems.textContent).toMatch(/No path yet for: billing, tech/);
    expect(problems.textContent).toMatch(/unsure or fails/);
  });

  it('asks for nothing when no policy is chosen yet', async () => {
    renderForm(DecisionRouterConfigForm, { type: 'router-decision', decision: {} });
    expect(await screen.findByTestId('policy-picker')).toBeTruthy();
    expect(screen.queryByTestId('decision-problems')).toBeNull();
  });
});
