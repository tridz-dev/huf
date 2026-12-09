// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { FlowCanvasPage } from './FlowCanvasPage';

const mocks = vi.hoisted(() => ({
  ctx: { activeFlow: null as unknown, error: null as string | null },
}));

vi.mock('../contexts/FlowContext', () => ({
  useFlowContext: () => ({
    setActiveFlow: vi.fn(),
    activeFlow: mocks.ctx.activeFlow,
    error: mocks.ctx.error,
    selectedNodeId: null,
    selectedEdgeId: null,
    setSelectedNode: vi.fn(),
    setSelectedEdge: vi.fn(),
  }),
}));
vi.mock('../components/FlowCanvas', () => ({ FlowCanvas: () => null }));
vi.mock('../components/RightSidebar', () => ({ RightSidebar: () => null }));

function renderPage() {
  return render(
    <MemoryRouter initialEntries={['/flows/f1']}>
      <Routes>
        <Route path="/flows/:flowId" element={<FlowCanvasPage />} />
        <Route path="/flows" element={<div>flow list</div>} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('FlowCanvasPage load failure', () => {
  afterEach(() => cleanup());

  it('shows the reason instead of loading forever when the fetch failed', () => {
    mocks.ctx = { activeFlow: null, error: 'Insufficient Permission for Flow Definition' };
    renderPage();
    expect(screen.getByTestId('flow-load-error').textContent).toContain('Insufficient Permission');
    expect(screen.queryByText('Loading flow...')).toBeNull();
  });

  it('keeps the loading state while the fetch is pending', () => {
    mocks.ctx = { activeFlow: null, error: null };
    renderPage();
    expect(screen.getByText('Loading flow...')).toBeTruthy();
  });
});
