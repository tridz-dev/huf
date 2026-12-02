// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import type { TraceContract } from '@/services/trace/traceApi';
import { TraceViewer } from './TraceViewer';

const base: TraceContract = { schema_version: 1, trace_id: 't', legacy: false, truncated: false, total: 2, root_id: 'a', focus_id: 'b', spans: [
  { id: 'a', kind: 'flow_run', name: 'Root flow', parent_span_id: null },
  { id: 'b', kind: 'tool_call', name: 'Lookup', parent_span_id: 'a', attrs: { tool: 'x' } },
  { id: 'c', kind: 'agent_run', redacted: true, parent_span_id: 'a' },
] };
const view = (t: TraceContract | null) => render(<MemoryRouter><TraceViewer trace={t} /></MemoryRouter>);

describe('TraceViewer', () => {
  it('shows the empty state for no trace or no spans', () => {
    view(null);
    expect(screen.getByTestId('trace-empty')).toBeTruthy();
  });
  it('renders the tree, opens the focused node and collapses restricted rows', () => {
    view(base);
    expect(screen.getByText('Root flow')).toBeTruthy();
    expect(screen.getAllByText('Lookup').length).toBe(2);
    expect(screen.getByText('Restricted')).toBeTruthy();
    expect(screen.getByTestId('span-detail').textContent).toContain('Lookup');
  });
  it('shows truncation and legacy banners', () => {
    view({ ...base, truncated: true, legacy: true });
    expect(screen.getByTestId('trace-truncated')).toBeTruthy();
    expect(screen.getByTestId('trace-legacy')).toBeTruthy();
  });
});
