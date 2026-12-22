// @vitest-environment jsdom
import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { handleHostUiMessage, resetHostUi } from '../hostUi';
import { useHostStepPanel } from '../useHostStepPanel';

const A = 'https://a.example';
const msg = (type: string, payload: object) => ({ ns: 'huf.flow.embed', v: 1, type, payload });

const ctx = vi.hoisted(() => ({
  selectedNodeId: 'n1' as string | null,
  nodes: [] as Array<{ id: string; data: Record<string, unknown> }>,
  updateNode: vi.fn(),
  canManage: true,
}));

vi.mock('@/contexts/FlowContext', () => ({
  useFlowContext: () => ({
    activeFlow: { nodes: ctx.nodes },
    selectedNodeId: ctx.selectedNodeId,
    getNode: (id: string) => ctx.nodes.find((n) => n.id === id),
    updateNode: ctx.updateNode,
  }),
}));
vi.mock('@/hooks/flow/useFlowPermissions', () => ({ useFlowPermissions: () => ({ canManage: ctx.canManage }) }));
vi.mock('@/components/flow/palette/embedScope', () => ({ embedApp: () => 'happiol' }));
vi.mock('@/lib/flow-graph/appNodeTypes', () => ({ getAppNodeType: () => undefined }));
vi.mock('@/lib/flow-graph/flowValidation', () => ({
  nodeKind: (n: { data: { actionConfig?: { type?: string } } }) => n.data.actionConfig?.type ?? 'unknown',
}));

function framed() {
  const postMessage = vi.fn();
  vi.spyOn(window, 'parent', 'get').mockReturnValue({ postMessage } as unknown as Window);
  (window as unknown as { frappe: unknown }).frappe = { boot: { huf_embed: { allowed_origins: [A] } } };
  return postMessage;
}

const sentTypes = (post: ReturnType<typeof vi.fn>) => post.mock.calls.map(([m]) => [m.type, m.payload]);

beforeEach(() => {
  ctx.selectedNodeId = 'n1';
  ctx.canManage = true;
  ctx.updateNode.mockReset();
  ctx.nodes = [{ id: 'n1', data: { nodeType: 'action', actionConfig: { type: 'send.message', template: 'welcome', secret: 'x' } } }];
});
afterEach(() => { resetHostUi(); vi.restoreAllMocks(); });

describe('useHostStepPanel handshake', () => {
  it('stays silent until the host asks for step_panel', () => {
    const post = framed();
    const { result } = renderHook(() => useHostStepPanel());
    expect(result.current).toBe(false);
    expect(post).not.toHaveBeenCalled();
  });

  it('reports the selected step with allow-listed scalars only, then reports the claim', () => {
    const post = framed();
    const { result } = renderHook(() => useHostStepPanel());
    act(() => { handleHostUiMessage(msg('host.init', { host_ui: ['step_panel'] })); });
    expect(sentTypes(post)).toEqual([['guest.step_selected', { node_id: 'n1', type: 'send.message', config: { template: 'welcome' }, can_edit: true }]]);
    expect(result.current).toBe(false);
    act(() => { handleHostUiMessage(msg('host.step_panel', { node_id: 'n1', owned: true })); });
    expect(result.current).toBe(true);
    act(() => { handleHostUiMessage(msg('host.step_panel', { node_id: 'n1', owned: false })); });
    expect(result.current).toBe(false);
  });

  it('does not claim a step other than the selected one', () => {
    framed();
    const { result } = renderHook(() => useHostStepPanel());
    act(() => { handleHostUiMessage(msg('host.init', { host_ui: ['step_panel'] })); });
    act(() => { handleHostUiMessage(msg('host.step_panel', { node_id: 'other', owned: true })); });
    expect(result.current).toBe(false);
  });

  it('sends node_id null for a non-action selection and does not repeat an identical report', () => {
    const post = framed();
    ctx.nodes = [{ id: 'n1', data: { nodeType: 'trigger' } }];
    const { rerender } = renderHook(() => useHostStepPanel());
    act(() => { handleHostUiMessage(msg('host.init', { host_ui: ['step_panel'] })); });
    rerender();
    expect(sentTypes(post)).toEqual([['guest.step_selected', { node_id: null }]]);
  });

  it('applies a valid host.step_patch to the unsaved flow and refuses a bad one', () => {
    framed();
    renderHook(() => useHostStepPanel());
    act(() => { handleHostUiMessage(msg('host.init', { host_ui: ['step_panel'] })); });
    act(() => { handleHostUiMessage(msg('host.step_patch', { node_id: 'n1', config: { template: 'promo_v2' } })); });
    expect(ctx.updateNode).toHaveBeenCalledTimes(1);
    const [id, update] = ctx.updateNode.mock.calls[0];
    expect(id).toBe('n1');
    expect(update.data.actionConfig).toMatchObject({ type: 'send.message', template: 'promo_v2', secret: 'x' });
    act(() => { handleHostUiMessage(msg('host.step_patch', { node_id: 'n1', config: { secret: 'y' } })); });
    act(() => { handleHostUiMessage(msg('host.step_patch', { node_id: 'n1', config: { category: 'other' } })); });
    expect(ctx.updateNode).toHaveBeenCalledTimes(1);
  });

  it('ignores patches when the viewer cannot manage the flow', () => {
    framed();
    ctx.canManage = false;
    renderHook(() => useHostStepPanel());
    act(() => { handleHostUiMessage(msg('host.init', { host_ui: ['step_panel'] })); });
    act(() => { handleHostUiMessage(msg('host.step_patch', { node_id: 'n1', config: { template: 'x' } })); });
    expect(ctx.updateNode).not.toHaveBeenCalled();
  });
});
