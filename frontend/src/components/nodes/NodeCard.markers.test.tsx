// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { Zap } from 'lucide-react';
import { ReactFlowProvider } from 'reactflow';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { NodeAnnotationsProvider } from '../flow/annotations/NodeAnnotationsContext';
import { NodeCard } from './NodeCard';

vi.mock('../flow/canvas/nodeComments', async (orig) => ({ ...(await orig<typeof import('../flow/canvas/nodeComments')>()), listNodeComments: vi.fn().mockResolvedValue([
  { name: 'c1', node_id: 'n1', content: 'x', owner: 'a', creation: null, orphaned: false },
]) }));
vi.mock('@/services/trace/flowDebugApi', () => ({ getBreakpoints: vi.fn().mockResolvedValue(['n1']), setBreakpoint: vi.fn() }));

afterEach(cleanup);

describe('NodeCard markers', () => {
  it('shows the breakpoint dot and comment badge on the card', async () => {
    render(
      <MemoryRouter>
        <ReactFlowProvider>
          <NodeAnnotationsProvider flowId="flow-1">
            <NodeCard id="n1" icon={Zap} title="Step" frameClass="" footer={null} status={{ kind: 'ready', text: 'Ready' }} />
          </NodeAnnotationsProvider>
        </ReactFlowProvider>
      </MemoryRouter>,
    );
    expect((await screen.findByTestId('flow-node-breakpoint-n1')).getAttribute('data-active')).toBe('true');
    expect(await screen.findByTestId('flow-node-comments-n1')).toBeTruthy();
  });
});
