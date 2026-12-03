// @vitest-environment jsdom
import { render, screen, waitFor } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';

const mockDb = vi.hoisted(() => ({ getDocList: vi.fn(), createDoc: vi.fn(), deleteDoc: vi.fn() }));
const mockProcedures = vi.hoisted(() => ({ getAgentProcedures: vi.fn() }));
const mockBindings = vi.hoisted(() => ({
  getAgentProcedureBindings: vi.fn(),
  createAgentProcedureBinding: vi.fn(),
  deleteAgentProcedureBinding: vi.fn(),
}));

vi.mock('@/lib/frappe-sdk', () => ({ db: mockDb }));
vi.mock('@/services/agentProcedureApi', () => mockProcedures);
vi.mock('@/services/agentProcedureBindingApi', () => mockBindings);
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import {
  ProcedureBindingsTab,
  flowBindingOptions,
  splitProcedureBindings,
} from './ProcedureBindingsTab';

describe('splitProcedureBindings', () => {
  it('keeps only rows that target a procedure', () => {
    const rows = [
      { name: 'b1', agent: 'a', procedure: 'p1' },
      { name: 'b2', agent: 'a', procedure: undefined as unknown as string },
    ];
    expect(splitProcedureBindings(rows).map((r) => r.name)).toEqual(['b1']);
  });
});

describe('flowBindingOptions', () => {
  it('offers exposed flows that are not yet bound', () => {
    const options = flowBindingOptions(
      [
        { name: 'flow-a', tool_name: 'lookup', exposed_version: 2 },
        { name: 'flow-b', tool_name: null },
      ],
      [{ name: 'fb1', agent: 'a', flow: 'flow-a' }],
    );
    expect(options).toEqual([{ value: 'flow-b', label: 'flow-b', subtitle: 'Flow' }]);
  });
});

describe('ProcedureBindingsTab flows as tools', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockProcedures.getAgentProcedures.mockResolvedValue({ data: [] });
    mockBindings.getAgentProcedureBindings.mockResolvedValue([]);
  });

  it('shows a flow tool binding and hides procedure-less rows from the procedure list', async () => {
    mockDb.getDocList.mockImplementation((doctypeName: string, opts: { filters?: unknown[] }) => {
      if (doctypeName === 'Flow Definition') {
        return Promise.resolve([{ name: 'flow-a', tool_name: 'lookup', exposed_version: 2 }]);
      }
      if (opts.filters?.some((f) => JSON.stringify(f).includes('Flow'))) {
        return Promise.resolve([{ name: 'fb1', agent: 'agent-1', flow: 'flow-a', enabled: 1 }]);
      }
      return Promise.resolve([]);
    });
    mockBindings.getAgentProcedureBindings.mockResolvedValue([
      { name: 'b-flow', agent: 'agent-1', procedure: undefined as unknown as string },
    ]);
    render(<ProcedureBindingsTab agentId="agent-1" />);
    expect(await screen.findByText('lookup')).toBeInTheDocument();
    expect(screen.getByText('No procedures bound yet.')).toBeInTheDocument();
  });

  it('shows no flow section content when the agent is not saved', () => {
    render(<ProcedureBindingsTab />);
    expect(screen.queryByText('Flows as tools')).toBeNull();
  });

  it('does not offer flows that are not exposed (server filter)', async () => {
    mockDb.getDocList.mockResolvedValue([]);
    render(<ProcedureBindingsTab agentId="agent-1" />);
    await waitFor(() => expect(mockDb.getDocList).toHaveBeenCalled());
    const exposedCall = mockDb.getDocList.mock.calls.find((c) => c[0] === 'Flow Definition');
    expect(exposedCall?.[1].filters).toEqual([['expose_as_tool', '=', 1]]);
  });
});
