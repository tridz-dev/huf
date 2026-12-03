// @vitest-environment jsdom
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const sdk = vi.hoisted(() => ({ getDocList: vi.fn(), post: vi.fn() }));
vi.mock('@/lib/frappe-sdk', () => ({
  db: { getDocList: sdk.getDocList },
  call: { post: sdk.post },
}));
vi.mock('@/layouts/PageFrame', () => ({
  PageFrame: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}));

import { EvalDashboardPage } from './EvalDashboardPage';
import { compareResults } from '@/services/eval/evalApi';

const runs = [
  { name: 'R1', agent: 'a', status: 'Completed', pass_rate: 100, total_cost: 0 },
  { name: 'R2', agent: 'a', status: 'Completed', pass_rate: 50, total_cost: 0 },
];

function mockDb(handlers: Record<string, unknown>) {
  sdk.getDocList.mockImplementation(async (dt: string, opts: { filters?: unknown[][] }) => {
    if (dt === 'Evaluation Result') {
      const run = opts.filters?.[0]?.[2] as string;
      return (handlers['Evaluation Result'] as Record<string, unknown>)[run];
    }
    return handlers[dt] ?? [];
  });
}

const renderPage = () => render(<MemoryRouter><EvalDashboardPage /></MemoryRouter>);

describe('compareResults', () => {
  it('flags pass->fail as regression and fail->pass as fixed', () => {
    const rows = compareResults(
      [{ name: '1', case: 'c1', status: 'Pass' }, { name: '2', case: 'c2', status: 'Fail' }, { name: '3', case: 'c3', status: 'Pass' }],
      [{ name: '4', case: 'c1', status: 'Fail' }, { name: '5', case: 'c2', status: 'Pass' }, { name: '6', case: 'c4', status: 'Pass' }],
    );
    const kind = Object.fromEntries(rows.map((r) => [r.case, r.kind]));
    expect(kind).toEqual({ c1: 'regression', c2: 'fixed', c3: 'removed', c4: 'new' });
  });
  it('handles empty input', () => expect(compareResults([], [])).toEqual([]));
});

describe('EvalDashboardPage', () => {
  beforeEach(() => {
    sdk.getDocList.mockReset();
    sdk.post.mockReset();
  });

  it('shows empty state', async () => {
    mockDb({});
    renderPage();
    expect(await screen.findByText(/No evaluation datasets yet/)).toBeTruthy();
  });

  it('surfaces a permission error from the API', async () => {
    sdk.getDocList.mockRejectedValue(new Error('Not permitted'));
    renderPage();
    expect((await screen.findByRole('alert')).textContent).toMatch(/permitted/i);
  });

  it('dry-runs then commits an import', async () => {
    mockDb({ 'Evaluation Dataset': [{ name: 'D1', dataset_name: 'D1', case_count: 0 }] });
    sdk.post.mockResolvedValue({ message: { created: 1, errors: [] } });
    renderPage();
    await userEvent.click(await screen.findByText('D1'));
    await userEvent.type(screen.getByLabelText('Import content'), 'x');
    await userEvent.click(screen.getByRole('button', { name: 'Validate' }));
    await waitFor(() => expect(sdk.post).toHaveBeenCalledWith('huf.ai.evals.api.import_dataset', expect.objectContaining({ dry_run: 1, dataset: 'D1' })));
    expect(await screen.findByLabelText('Import report')).toBeTruthy();
    await userEvent.click(screen.getByRole('button', { name: 'Import' }));
    await waitFor(() => expect(sdk.post).toHaveBeenLastCalledWith('huf.ai.evals.api.import_dataset', expect.objectContaining({ dry_run: 0 })));
  });

  it('shows import errors', async () => {
    mockDb({ 'Evaluation Dataset': [{ name: 'D1', dataset_name: 'D1' }] });
    sdk.post.mockRejectedValue(new Error('Evaluations are not enabled'));
    renderPage();
    await userEvent.click(await screen.findByText('D1'));
    await userEvent.type(screen.getByLabelText('Import content'), 'x');
    await userEvent.click(screen.getByRole('button', { name: 'Validate' }));
    expect((await screen.findAllByRole('alert'))[0].textContent).toMatch(/not enabled/);
  });

  it('compares two runs and highlights regressions', async () => {
    mockDb({
      'Evaluation Dataset': [{ name: 'D1', dataset_name: 'D1' }],
      'Evaluation Run': runs,
      'Evaluation Result': {
        R1: [{ name: 'a', case: 'c1', status: 'Pass' }],
        R2: [{ name: 'b', case: 'c1', status: 'Fail' }],
      },
    });
    renderPage();
    await userEvent.click(await screen.findByRole('tab', { name: 'Runs' }));
    await userEvent.click(await screen.findByLabelText('Compare R1'));
    await userEvent.click(screen.getByLabelText('Compare R2'));
    await userEvent.click(screen.getByRole('tab', { name: 'Compare' }));
    expect(await screen.findByText(/1 regression$/)).toBeTruthy();
    expect(document.querySelector('tr[data-kind="regression"]')).toBeTruthy();
  });

  it('asks for two runs when fewer selected', async () => {
    mockDb({});
    renderPage();
    await userEvent.click(await screen.findByRole('tab', { name: 'Compare' }));
    expect(screen.getByText(/Select exactly two runs/)).toBeTruthy();
  });
});
