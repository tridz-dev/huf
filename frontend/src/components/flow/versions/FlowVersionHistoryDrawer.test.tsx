// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

const api = vi.hoisted(() => ({
  listFlowVersions: vi.fn(),
  diffFlowVersions: vi.fn(),
  rollbackFlowVersion: vi.fn(),
  restoreFlowVersionToDraft: vi.fn(),
}));
vi.mock('./flowVersionApi', () => api);
vi.mock('@/lib/toast', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import { FlowVersionHistoryDrawer } from './FlowVersionHistoryDrawer';
import { FlowVersionDiffView } from './FlowVersionDiffView';
import type { FlowVersionDiff } from './flowVersion.types';

const rows = [
  { name: 'v2', flow: 'f1', version_number: 2, published_by: 'a@x.com', node_count: 3, note: 'second' },
  { name: 'v1', flow: 'f1', version_number: 1, node_count: 2 },
];
const diff: FlowVersionDiff = {
  flow_id: 'f1', from: 1, to: 'current', identical: false,
  added: [{ id: 'n3', type: 'send' }], removed: [], changed: [{ id: 'n2', fields: ['config.x'] }], meta_changed: [],
  summary: { added: 1, removed: 0, changed: 1, meta: 0 },
};

beforeEach(() => {
  Object.values(api).forEach((m) => m.mockReset());
  api.listFlowVersions.mockResolvedValue(rows);
  api.diffFlowVersions.mockResolvedValue(diff);
  api.rollbackFlowVersion.mockResolvedValue({ flow_id: 'f1', status: 'Active' });
  api.restoreFlowVersionToDraft.mockResolvedValue({ flow_id: 'f1', status: 'Draft' });
});
afterEach(cleanup);

const open = (props = {}) =>
  render(<FlowVersionHistoryDrawer flowId="f1" open onOpenChange={vi.fn()} canManage onApplied={vi.fn()} {...props} />);

describe('FlowVersionHistoryDrawer', () => {
  it('shows rollback of only for a real source version and formats the time', async () => {
    api.listFlowVersions.mockResolvedValue([
      { name: 'v3', flow: 'f1', version_number: 3, rolled_back_from: 1, published_at: '2026-01-02 03:04:05' },
      { name: 'v2', flow: 'f1', version_number: 2, rolled_back_from: 0, published_at: '2026-01-01 03:04:05' },
    ]);
    open();
    expect(await screen.findByTestId('flow-version-row-3')).toHaveTextContent('rollback of 1');
    expect(screen.getByTestId('flow-version-row-2')).not.toHaveTextContent('rollback of');
    expect(screen.getByTestId('flow-version-row-3')).not.toHaveTextContent('2026-01-02 03:04:05');
  });

  it('hides UI-only fields from the changed list', () => {
    render(<FlowVersionDiffView diff={{ ...diff, changed: [{ id: 'n2', fields: ['_icon', '_position.x', 'config.x'] }] }} />);
    const changed = screen.getByTestId('flow-version-diff-changed');
    expect(changed).toHaveTextContent('config.x');
    expect(changed).not.toHaveTextContent('_position');
  });

  it('lists versions and shows the diff of the picked one', async () => {
    open();
    await userEvent.click(await screen.findByTestId('flow-version-row-1'));
    expect(api.diffFlowVersions).toHaveBeenCalledWith('f1', 1, 'current');
    expect(await screen.findByTestId('flow-version-diff-added')).toHaveTextContent('n3');
    expect(screen.getByTestId('flow-version-diff-changed')).toHaveTextContent('config.x');
  });

  it('shows an empty state and an error state', async () => {
    api.listFlowVersions.mockResolvedValueOnce([]);
    const { unmount } = open();
    expect(await screen.findByTestId('flow-version-empty')).toBeInTheDocument();
    unmount();
    api.listFlowVersions.mockRejectedValueOnce(new Error('denied'));
    open();
    expect(await screen.findByTestId('flow-version-error')).toHaveTextContent('denied');
  });

  it('hides rollback and restore for read-only viewers', async () => {
    open({ canManage: false });
    await userEvent.click(await screen.findByTestId('flow-version-row-2'));
    await screen.findByTestId('flow-version-detail');
    expect(screen.queryByTestId('flow-version-rollback')).toBeNull();
    expect(screen.queryByTestId('flow-version-restore')).toBeNull();
  });

  it('rollback needs the confirm step and sends the note', async () => {
    const onApplied = vi.fn();
    open({ onApplied });
    await userEvent.click(await screen.findByTestId('flow-version-row-1'));
    await userEvent.click(await screen.findByTestId('flow-version-rollback'));
    expect(api.rollbackFlowVersion).not.toHaveBeenCalled();
    await userEvent.type(screen.getByTestId('flow-version-rollback-note'), 'back to good');
    await userEvent.click(screen.getByTestId('flow-version-rollback-go'));
    await waitFor(() => expect(api.rollbackFlowVersion).toHaveBeenCalledWith('f1', 1, 'back to good'));
    expect(onApplied).toHaveBeenCalled();
  });

  it('cancel in the confirm does not roll back; a failed rollback does not reload', async () => {
    const onApplied = vi.fn();
    open({ onApplied });
    await userEvent.click(await screen.findByTestId('flow-version-row-1'));
    await userEvent.click(await screen.findByTestId('flow-version-rollback'));
    await userEvent.click(screen.getByTestId('flow-version-rollback-cancel'));
    expect(api.rollbackFlowVersion).not.toHaveBeenCalled();
    api.rollbackFlowVersion.mockRejectedValueOnce(new Error('no'));
    await userEvent.click(screen.getByTestId('flow-version-rollback'));
    await userEvent.click(screen.getByTestId('flow-version-rollback-go'));
    await waitFor(() => expect(api.rollbackFlowVersion).toHaveBeenCalledTimes(1));
    expect(onApplied).not.toHaveBeenCalled();
  });

  it('restore to draft calls the restore API', async () => {
    open();
    await userEvent.click(await screen.findByTestId('flow-version-row-2'));
    await userEvent.click(await screen.findByTestId('flow-version-restore'));
    await waitFor(() => expect(api.restoreFlowVersionToDraft).toHaveBeenCalledWith('f1', 2));
  });
});

describe('FlowVersionDiffView', () => {
  it('says when nothing differs and uses step names', () => {
    const { rerender } = render(<FlowVersionDiffView diff={{ ...diff, identical: true, added: [], changed: [] }} />);
    expect(screen.getByTestId('flow-version-diff-identical')).toBeInTheDocument();
    rerender(<FlowVersionDiffView diff={diff} stepName={(id) => (id === 'n3' ? 'Send mail' : undefined)} />);
    expect(screen.getByTestId('flow-version-diff-added')).toHaveTextContent('Send mail');
  });
});
