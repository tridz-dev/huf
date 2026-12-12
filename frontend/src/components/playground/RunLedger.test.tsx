// @vitest-environment jsdom
import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { RunLedger } from './RunLedger';
import type { LedgerEntry } from './ledgerStorage';
import { emptyPlaygroundConfig } from './types';

const entry = (id: string, over: Partial<LedgerEntry> = {}): LedgerEntry => ({
  id,
  ranAt: new Date(2026, 11, 12, 9, 5, 7).getTime(),
  status: 'ok',
  model: `model-${id}`,
  latencyMs: 1500,
  tokens: 42,
  config: { ...emptyPlaygroundConfig(), prompt: `prompt ${id}` },
  ...over,
});

function mount(entries: LedgerEntry[], extra: { latestEntryId?: string } = {}) {
  const onRestore = vi.fn();
  const onSaveAsTemplate = vi.fn();
  render(
    <RunLedger
      entries={entries}
      latestEntryId={extra.latestEntryId}
      onRestore={onRestore}
      onSaveAsTemplate={onSaveAsTemplate}
    />,
  );
  return { onRestore, onSaveAsTemplate };
}

const rows = () => screen.getAllByTitle("Restore this run's config and prompt");

describe('RunLedger', () => {
  it('shows the empty state when there are no runs', () => {
    mount([]);
    expect(screen.getByText(/No runs yet/)).toBeInTheDocument();
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });

  it('renders rows in the order given (callers pass newest first)', () => {
    mount([entry('new'), entry('old')]);
    const ids = rows().map((row) => within(row).getByText(/^model-/).textContent);
    expect(ids).toEqual(['model-new', 'model-old']);
  });

  it('shows the ok and held status labels', () => {
    mount([entry('a', { status: 'ok' }), entry('b', { status: 'held' })]);
    expect(screen.getByText('ok')).toBeInTheDocument();
    expect(screen.getByText('held')).toBeInTheDocument();
  });

  it('formats latency in seconds and tokens with a unit', () => {
    mount([entry('a', { latencyMs: 1500, tokens: 42 })]);
    expect(screen.getByText('1.5s')).toBeInTheDocument();
    expect(screen.getByText('42 tok')).toBeInTheDocument();
  });

  it('renders a dash, never NaN, for missing latency, tokens or model', () => {
    mount([entry('a', { latencyMs: undefined, tokens: undefined, model: '' })]);
    const row = rows()[0];
    const dashes = within(row).getAllByText('—');
    expect(dashes).toHaveLength(3);
    expect(row.textContent).not.toContain('NaN');
    expect(row.textContent).not.toContain('undefined');
  });

  it('renders a zero token count as "0 tok", not a dash', () => {
    mount([entry('a', { tokens: 0 })]);
    expect(screen.getByText('0 tok')).toBeInTheDocument();
  });

  it('marks the latest entry with the drop-in animation only', () => {
    mount([entry('new'), entry('old')], { latestEntryId: 'new' });
    const [newRow, oldRow] = rows();
    expect(newRow.className).toContain('animate-drop');
    expect(oldRow.className).not.toContain('animate-drop');
  });

  it('restores the entry on click', () => {
    const { onRestore } = mount([entry('a')]);
    fireEvent.click(rows()[0]);
    expect(onRestore).toHaveBeenCalledTimes(1);
    expect(onRestore).toHaveBeenCalledWith(expect.objectContaining({ id: 'a' }));
  });

  it('restores the entry on Enter and Space, and ignores other keys', () => {
    const { onRestore } = mount([entry('a')]);
    const row = rows()[0];
    fireEvent.keyDown(row, { key: 'Enter' });
    fireEvent.keyDown(row, { key: ' ' });
    fireEvent.keyDown(row, { key: 'Escape' });
    expect(onRestore).toHaveBeenCalledTimes(2);
  });

  it('saves as template without also restoring the run', () => {
    const { onRestore, onSaveAsTemplate } = mount([entry('a')]);
    fireEvent.click(screen.getByRole('button', { name: 'Save prompt as template' }));
    expect(onSaveAsTemplate).toHaveBeenCalledWith(expect.objectContaining({ id: 'a' }));
    expect(onRestore).not.toHaveBeenCalled();
  });
});
