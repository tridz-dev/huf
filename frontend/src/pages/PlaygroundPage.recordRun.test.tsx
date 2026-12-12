// @vitest-environment jsdom
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { LedgerEntry } from '@/components/playground';
import type { PlaygroundConfig, RunOutcome } from '@/components/playground/types';

const h = vi.hoisted(() => ({
  toast: { error: vi.fn(), success: vi.fn(), info: vi.fn() },
  saveLedgerEntries: vi.fn(),
  loadLedgerEntries: vi.fn(),
  // One run/draft spy per slot (playground, compare A, compare B), in hook call order.
  runs: [vi.fn(), vi.fn(), vi.fn()],
  record: { current: null as null | ((config: unknown, outcome: unknown) => void) },
  slotCalls: 0,
  ledger: { current: null as null | { entries: unknown[]; latestEntryId?: string; onRestore: (e: unknown) => void; onSaveAsTemplate: (e: unknown) => void } },
  views: { playground: null as null | Record<string, unknown>, compare: null as null | Record<string, unknown> },
  slotRunning: [false, false, false],
}));

vi.mock('sonner', () => ({ toast: h.toast }));
vi.mock('@/components/ui/sidebar', () => ({ useSidebar: () => ({ setOpen: vi.fn() }) }));
vi.mock('@/components/playground/DecisionPlaygroundPanel', () => ({
  DecisionPlaygroundPanel: ({ runRequest }: { runRequest: number }) => <div data-testid="decision" data-run-request={runRequest} />,
}));
vi.mock('@/components/playground', async () => {
  const actual = await vi.importActual<typeof import('@/components/playground')>('@/components/playground');
  return {
    ...actual,
    loadLedgerEntries: h.loadLedgerEntries,
    saveLedgerEntries: h.saveLedgerEntries,
    PlaygroundShell: ({ mode, onRun, running, canSaveTemplate, children }: Record<string, unknown>) => (
      <div data-testid="shell" data-mode={mode as string} data-can-save={String(canSaveTemplate)}>
        <button type="button" onClick={onRun as () => void}>
          shell-run {running ? 'busy' : 'idle'}
        </button>
        {children as ReactNode}
      </div>
    ),
    PlaygroundView: (props: Record<string, unknown>) => {
      h.views.playground = props;
      h.ledger.current = props.ledger as never;
      return <div data-testid="chat-view" />;
    },
    CompareView: (props: Record<string, unknown>) => {
      h.views.compare = props;
      h.ledger.current = props.ledger as never;
      return <div data-testid="compare-view" />;
    },
    SaveTemplateDialog: () => null,
    TemplatePickerDialog: () => null,
    usePlaygroundSlot: (_config: unknown, _onChange: unknown, recordRun: (c: unknown, o: unknown) => void) => {
      const idx = h.slotCalls++ % 3;
      h.record.current = recordRun;
      return { state: { running: h.slotRunning[idx], generating: false, evaluating: false, result: null, evaluation: null }, run: h.runs[idx], draft: vi.fn() };
    },
  };
});
vi.mock('@/services/agentApi', () => ({ getAgents: vi.fn() }));
vi.mock('@/services/providerApi', () => ({ getProviders: vi.fn() }));

import { getAgents } from '@/services/agentApi';
import { getProviders } from '@/services/providerApi';
import { PlaygroundPage } from './PlaygroundPage';

const cfg = (over: Partial<PlaygroundConfig> = {}): PlaygroundConfig => ({
  agentName: '', provider: 'p', model: 'cfg-model', prompt: 'hi', evaluationCriteria: '', temperature: '', maxTokens: '', ...over,
});

async function mount(path = '/playground') {
  render(
    <MemoryRouter initialEntries={[path]}>
      <PlaygroundPage />
    </MemoryRouter>,
  );
  await waitFor(() => expect(h.ledger.current).not.toBeNull());
}
const record = (config: PlaygroundConfig, outcome: RunOutcome) => act(() => h.record.current!(config, outcome));
const entries = () => h.ledger.current!.entries as LedgerEntry[];

beforeEach(() => {
  vi.clearAllMocks();
  h.slotCalls = 0;
  h.ledger.current = null;
  h.views.playground = null;
  h.views.compare = null;
  h.slotRunning = [false, false, false];
  h.loadLedgerEntries.mockReturnValue([]);
  vi.mocked(getAgents).mockResolvedValue([] as never);
  vi.mocked(getProviders).mockResolvedValue([] as never);
});

describe('recordRun', () => {
  it('records a success as ok with tokens summed from input and output', async () => {
    await mount();
    record(cfg(), { success: true, response: 'r', latencyMs: 250, inputTokens: 10, outputTokens: 32, model: 'actual-model' });
    expect(entries()).toHaveLength(1);
    expect(entries()[0]).toMatchObject({ status: 'ok', tokens: 42, latencyMs: 250, model: 'actual-model' });
  });

  it('leaves tokens undefined when neither count is reported', async () => {
    await mount();
    record(cfg(), { success: true, response: 'r' });
    expect(entries()[0].tokens).toBeUndefined();
    expect(entries()[0].latencyMs).toBeUndefined();
  });

  it('counts a missing side as zero when only one token count is reported', async () => {
    await mount();
    record(cfg(), { success: true, inputTokens: 7 });
    record(cfg(), { success: true, outputTokens: 5 });
    expect(entries().map((e) => e.tokens)).toEqual([5, 7]);
  });

  it('keeps an explicit zero token count as 0 rather than undefined', async () => {
    await mount();
    record(cfg(), { success: true, inputTokens: 0, outputTokens: 0 });
    expect(entries()[0].tokens).toBe(0);
  });

  it('records a failure as held and falls back to the configured model', async () => {
    await mount();
    record(cfg({ model: 'cfg-model' }), { success: false, error: 'boom' });
    expect(entries()[0]).toMatchObject({ status: 'held', model: 'cfg-model' });
  });

  it('snapshots the config so later edits to the caller object do not leak in', async () => {
    await mount();
    const config = cfg({ prompt: 'before' });
    record(config, { success: true });
    config.prompt = 'after';
    expect(entries()[0].config.prompt).toBe('before');
    expect(entries()[0].config).not.toBe(config);
  });

  it('puts the newest entry first, marks it latest and persists the list', async () => {
    await mount();
    record(cfg({ prompt: 'first' }), { success: true });
    record(cfg({ prompt: 'second' }), { success: false });
    expect(entries().map((e) => e.config.prompt)).toEqual(['second', 'first']);
    expect(h.ledger.current!.latestEntryId).toBe(entries()[0].id);
    expect(new Set(entries().map((e) => e.id)).size).toBe(2);
    const lastSaved = h.saveLedgerEntries.mock.calls.at(-1)![0] as LedgerEntry[];
    expect(lastSaved.map((e) => e.config.prompt)).toEqual(['second', 'first']);
    expect(h.saveLedgerEntries).toHaveBeenCalledTimes(2);
  });

  it('keeps only the newest 50 of 51 runs and saves the capped list', async () => {
    await mount();
    for (let i = 1; i <= 51; i++) record(cfg({ prompt: `run-${i}` }), { success: true });
    expect(entries()).toHaveLength(50);
    expect(entries()[0].config.prompt).toBe('run-51');
    expect(entries()[49].config.prompt).toBe('run-2');
    expect(entries().some((e) => e.config.prompt === 'run-1')).toBe(false);
    const lastSaved = h.saveLedgerEntries.mock.calls.at(-1)![0] as LedgerEntry[];
    expect(lastSaved).toHaveLength(50);
  });

  it('seeds the ledger from storage and caps new runs on top of it', async () => {
    const stored = Array.from({ length: 50 }, (_, i) => ({ id: `s${i}`, ranAt: i, status: 'ok', model: 'm', config: cfg({ prompt: `s${i}` }) }));
    h.loadLedgerEntries.mockReturnValue(stored);
    await mount();
    expect(entries()).toHaveLength(50);
    record(cfg({ prompt: 'new' }), { success: true });
    expect(entries()).toHaveLength(50);
    expect(entries()[0].config.prompt).toBe('new');
    expect(entries().at(-1)!.id).toBe('s48');
  });
});

describe('load errors', () => {
  it('toasts "Failed to load agents" and still renders when agents reject', async () => {
    vi.mocked(getAgents).mockRejectedValue(new Error('agents 500'));
    await mount();
    expect(h.toast.error).toHaveBeenCalledWith(expect.stringMatching(/^Failed to load agents.*agents 500/));
    expect(h.toast.error).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId('chat-view')).toBeVisible();
    expect(h.views.playground!.providers).toEqual([]);
  });

  it('toasts "Failed to load providers" and keeps the agents that did load', async () => {
    vi.mocked(getAgents).mockResolvedValue([{ name: 'a1' }] as never);
    vi.mocked(getProviders).mockRejectedValue(new Error('providers 500'));
    await mount();
    expect(h.toast.error).toHaveBeenCalledWith(expect.stringMatching(/^Failed to load providers.*providers 500/));
    expect(h.toast.error).toHaveBeenCalledTimes(1);
    expect(h.views.playground!.agents).toEqual([{ name: 'a1' }]);
  });

  it('toasts both failures when both calls reject', async () => {
    vi.mocked(getAgents).mockRejectedValue(new Error('x'));
    vi.mocked(getProviders).mockRejectedValue(new Error('y'));
    await mount();
    expect(h.toast.error).toHaveBeenCalledTimes(2);
  });

  it('accepts a paged { items } response as well as a plain array', async () => {
    vi.mocked(getAgents).mockResolvedValue({ items: [{ name: 'paged' }] } as never);
    vi.mocked(getProviders).mockResolvedValue({ items: [{ provider_name: 'prov' }] } as never);
    await mount();
    expect(h.views.playground!.agents).toEqual([{ name: 'paged' }]);
    expect(h.views.playground!.providers).toEqual([{ provider_name: 'prov' }]);
  });
});

describe('ledger interactions and primary run', () => {
  const entry = (): LedgerEntry => ({ id: 'e', ranAt: 1, status: 'ok', model: 'm', config: cfg({ prompt: 'restored prompt' }) });

  it('restores an entry into the single bench as a copy and confirms with a toast', async () => {
    await mount();
    const e = entry();
    act(() => h.ledger.current!.onRestore(e));
    expect((h.views.playground!.config as PlaygroundConfig).prompt).toBe('restored prompt');
    expect(h.views.playground!.config).not.toBe(e.config);
    expect(h.toast.success).toHaveBeenCalledWith('Restored run into the bench');
  });

  it('restores into column A only when in compare mode', async () => {
    await mount('/playground?mode=compare');
    act(() => h.ledger.current!.onRestore(entry()));
    expect((h.views.compare!.configA as PlaygroundConfig).prompt).toBe('restored prompt');
    expect((h.views.compare!.configB as PlaygroundConfig).prompt).toBe('');
  });

  it('refuses to save a promptless entry as a template', async () => {
    await mount();
    act(() => h.ledger.current!.onSaveAsTemplate({ ...entry(), config: cfg({ prompt: '   ' }) }));
    expect(h.toast.error).toHaveBeenCalledWith('That run has no prompt to save');
  });

  it('runs only the bench slot in playground mode', async () => {
    await mount();
    fireEvent.click(screen.getByRole('button', { name: /shell-run/ }));
    expect(h.runs[0]).toHaveBeenCalledTimes(1);
    expect(h.runs[1]).not.toHaveBeenCalled();
    expect(h.runs[2]).not.toHaveBeenCalled();
  });

  it('runs both columns, and not the bench, in compare mode', async () => {
    await mount('/playground?mode=compare');
    fireEvent.click(screen.getByRole('button', { name: /shell-run/ }));
    expect(h.runs[1]).toHaveBeenCalledTimes(1);
    expect(h.runs[2]).toHaveBeenCalledTimes(1);
    expect(h.runs[0]).not.toHaveBeenCalled();
  });

  it('bumps the decision run request instead of running a slot in decision mode', async () => {
    h.ledger.current = {} as never;
    render(
      <MemoryRouter initialEntries={['/playground?mode=decision']}>
        <PlaygroundPage />
      </MemoryRouter>,
    );
    const panel = await screen.findByTestId('decision');
    expect(panel).toHaveAttribute('data-run-request', '0');
    fireEvent.click(screen.getByRole('button', { name: /shell-run/ }));
    expect(screen.getByTestId('decision')).toHaveAttribute('data-run-request', '1');
    expect(h.runs.every((r) => r.mock.calls.length === 0)).toBe(true);
  });

  it('reports the shell as running when either compare column is running', async () => {
    h.slotRunning = [false, false, true];
    await mount('/playground?mode=compare');
    expect(screen.getByRole('button', { name: /shell-run busy/ })).toBeVisible();
  });

  it('only allows saving a template when the active prompt is non-blank', async () => {
    await mount();
    expect(screen.getByTestId('shell')).toHaveAttribute('data-can-save', 'false');
  });
});
