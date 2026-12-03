// @vitest-environment jsdom
import { renderHook } from '@testing-library/react';
import type { Dispatch, SetStateAction } from 'react';
import { describe, expect, it, vi } from 'vitest';
import type { Flow } from '../../types/flow.types';
import { useFlowRealtimeStatus } from './useFlowRealtimeStatus';

const events = ['flow_node_start', 'flow_node_end', 'flow_paused', 'flow_completed', 'flow_error'];

function emit(event: string, detail: unknown) {
  window.dispatchEvent(new CustomEvent(`frappe:${event}`, { detail }));
}

function makeFlow(id: string): Flow {
  return {
    id,
    name: id,
    status: 'active',
    nodes: [{ id: 'node-1', position: { x: 0, y: 0 }, data: { label: 'Step', nodeType: 'action', configured: true, status: 'running' } }],
    edges: [],
    createdAt: new Date(0),
    updatedAt: new Date(0),
    version: 1,
  };
}

describe('useFlowRealtimeStatus', () => {
  it('ignores other flows and events without a flow identity', () => {
    const setFlow = vi.fn();
    const refresh = vi.fn();
    renderHook(() => useFlowRealtimeStatus('flow-a', setFlow, refresh));

    for (const event of events) {
      emit(event, { flow_id: 'flow-b', node_id: 'node-1', status: 'success' });
      emit(event, null);
    }
    emit('flow_error', { flow_id: 'flow-b' });

    expect(setFlow).not.toHaveBeenCalled();
    expect(refresh).not.toHaveBeenCalled();
  });

  it('replaces the listener when the selected flow changes', () => {
    const setFlow = vi.fn();
    const refresh = vi.fn();
    const { rerender } = renderHook(({ id }) => useFlowRealtimeStatus(id, setFlow, refresh), {
      initialProps: { id: 'flow-a' },
    });
    rerender({ id: 'flow-b' });
    emit('flow_node_start', { flow_id: 'flow-a', node_id: 'node-1' });
    expect(setFlow).not.toHaveBeenCalled();

    emit('flow_node_start', { flow_id: 'flow-b', node_id: 'node-1' });
    expect(setFlow).toHaveBeenCalledOnce();
    expect(setFlow.mock.calls[0][0](makeFlow('flow-b')).nodes[0].data.status).toBe('running');
  });

  it('applies matching events and refreshes after matching completion', () => {
    const setFlow = vi.fn<Dispatch<SetStateAction<Flow | null>>>();
    const refresh = vi.fn();
    renderHook(() => useFlowRealtimeStatus('flow-a', setFlow, refresh));
    emit('flow_completed', { flow_id: 'flow-a', node_id: 'node-1' });

    const [update] = setFlow.mock.calls[0];
    if (typeof update !== 'function') throw new Error('Expected a functional state update');
    expect(update(makeFlow('flow-a'))?.nodes[0].data.status).toBe('success');
    expect(refresh).toHaveBeenCalledOnce();
    const newSelection = makeFlow('flow-b');
    expect(update(newSelection)).toBe(newSelection);
  });
});
