// @vitest-environment jsdom
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { ProblemsView } from './ProblemsView';

const api = vi.hoisted(() => ({ getProblems: vi.fn(), retryProblems: vi.fn(), getProblemCount: vi.fn() }));
vi.mock('@/services/knowledge/problemsApi', () => api);
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const row = (id: string) => ({ id, document: `${id}.pdf`, source: 'S', source_label: 'Handbook', reason: '', agents: ['Support Bot'], modified: '' });
const data = (n = 7) => ({
  groups: [
    { id: 'failed:pw', kind: 'failed', title: 'This file is protected with a password.', detail: 'x', unit: 'documents', count: n, action: { type: 'retry', label: 'Retry these' }, rows: Array.from({ length: Math.min(n, 5) }, (_, i) => row(`d${i}`)), agents: ['Support Bot'] },
  ],
  totals: { failed_documents: n, stalled: 0, misconfigured: 0, agents_affected: 1, problems: n },
});

describe('ProblemsView', () => {
  beforeEach(() => {
    api.getProblems.mockReset().mockResolvedValue(data());
    api.retryProblems.mockReset().mockResolvedValue({ retried: 7, skipped: 0 });
  });
  const view = () => render(<MemoryRouter><ProblemsView /></MemoryRouter>);

  it('groups by cause with totals and affected agents', async () => {
    view();
    expect(await screen.findByText('This file is protected with a password.')).toBeInTheDocument();
    expect(screen.getByText('7 documents')).toBeInTheDocument();
    expect(screen.getAllByText('Support Bot').length).toBeGreaterThan(0);
    expect(screen.getByText('+ 2 more documents. Show all')).toBeInTheDocument();
  });

  it('retries failed only and reloads', async () => {
    view();
    fireEvent.click(await screen.findByRole('button', { name: /retry failed only \(7 docs\)/i }));
    await waitFor(() => expect(api.retryProblems).toHaveBeenCalledWith(''));
    await waitFor(() => expect(api.getProblems.mock.calls.length).toBeGreaterThan(1));
  });

  it('per-group retry passes the group id', async () => {
    view();
    fireEvent.click(await screen.findByRole('button', { name: 'Retry these' }));
    await waitFor(() => expect(api.retryProblems).toHaveBeenCalledWith('failed:pw'));
  });

  it('shows the empty state when nothing is wrong', async () => {
    api.getProblems.mockResolvedValue({ groups: [], totals: { failed_documents: 0, stalled: 0, misconfigured: 0, agents_affected: 0, problems: 0 } });
    view();
    expect(await screen.findByText('Nothing needs attention')).toBeInTheDocument();
  });

  it('shows an error with retry when loading fails', async () => {
    api.getProblems.mockRejectedValue(new Error('boom'));
    view();
    expect(await screen.findByText('Could not load problems')).toBeInTheDocument();
  });
});
