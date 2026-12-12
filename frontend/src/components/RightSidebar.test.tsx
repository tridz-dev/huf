// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

const ctx = vi.hoisted(() => ({
  value: {
    activeFlow: { id: 'f', nodes: [{ id: 'r' }], edges: [] as unknown[] },
    selectedNodeId: 'r',
    selectedEdgeId: null,
  },
}));

vi.mock('../contexts/FlowContext', () => ({ useFlowContext: () => ctx.value }));
vi.mock('@/hooks/flow/useFlowPermissions', () => ({ useFlowPermissions: () => ({ canManage: true }) }));
vi.mock('./flow/frame/StepFrame', () => ({ StepFrame: () => <div data-testid="flow-step-frame" /> }));
vi.mock('./flow/annotations/NodeCommentsPanel', () => ({ NodeCommentsPanel: () => <div data-testid="node-comments" /> }));
vi.mock('./flow/annotations/RemovedStepComments', () => ({ RemovedStepComments: () => null }));
vi.mock('./flow/canvas/EdgeConnectionPanel', () => ({ EdgeConnectionPanel: () => null }));
vi.mock('./flow/DeleteStepDialog', () => ({ DeleteStepDialog: () => null }));
vi.mock('./flow/frame/frameStore', () => ({ resetFrame: () => {} }));

import { RightSidebar } from './RightSidebar';

afterEach(cleanup);

describe('RightSidebar', () => {
  it('keys the step frame and its comments panel apart so an edge change never duplicates the frame', () => {
    const errors = vi.spyOn(console, 'error').mockImplementation(() => {});
    const { rerender } = render(<RightSidebar onToggle={() => {}} />);
    ctx.value = { ...ctx.value, activeFlow: { ...ctx.value.activeFlow, edges: [{ id: 'e1' }] } };
    rerender(<RightSidebar onToggle={() => {}} />);
    expect(screen.getAllByTestId('flow-step-frame')).toHaveLength(1);
    expect(screen.getAllByTestId('node-comments')).toHaveLength(1);
    const dupKey = errors.mock.calls.filter((c) => String(c[0]).includes('same key'));
    expect(dupKey).toHaveLength(0);
    errors.mockRestore();
  });
});
