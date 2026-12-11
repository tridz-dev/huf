// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { DeleteStepDialog } from './DeleteStepDialog';
import { NodeAnnotationsProvider } from './annotations/NodeAnnotationsContext';

vi.mock('../../contexts/FlowContext', () => ({
  useFlowContext: () => ({ activeFlow: { id: 'f', nodes: [{ id: 'n1', data: { label: 'Step one' } }], edges: [] }, deleteNode: vi.fn(), deleteNodes: vi.fn() }),
}));
const comments = vi.hoisted(() => ({ listNodeComments: vi.fn(), addNodeComment: vi.fn() }));
vi.mock('./canvas/nodeComments', async (orig) => ({ ...(await orig<typeof import('./canvas/nodeComments')>()), ...comments }));
vi.mock('@/services/trace/flowDebugApi', () => ({ getBreakpoints: vi.fn().mockResolvedValue([]), setBreakpoint: vi.fn() }));

const row = (name: string, node_id: string) => ({ name, node_id, content: 'x', owner: 'a', creation: null, orphaned: false });
afterEach(cleanup);

describe('DeleteStepDialog comments note', () => {
  it('mentions comments kept under Removed steps', async () => {
    comments.listNodeComments.mockResolvedValue([row('c1', 'n1'), row('c2', 'n1')]);
    render(<NodeAnnotationsProvider flowId="f"><DeleteStepDialog nodeId="n1" onOpenChange={() => {}} /></NodeAnnotationsProvider>);
    const note = await screen.findByTestId('flow-node-delete-comments');
    expect(note.textContent).toContain('This step has 2 comments.');
    expect(note.textContent).toContain("Removed steps' comments");
  });

  it('says nothing without comments', async () => {
    comments.listNodeComments.mockResolvedValue([]);
    render(<NodeAnnotationsProvider flowId="f"><DeleteStepDialog nodeId="n1" onOpenChange={() => {}} /></NodeAnnotationsProvider>);
    await screen.findByTestId('flow-node-delete-title');
    expect(screen.queryByTestId('flow-node-delete-comments')).toBeNull();
  });
});
