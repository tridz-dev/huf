// @vitest-environment jsdom
import { fireEvent, render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { TooltipProvider } from '@/components/ui/tooltip';
import { CompareView } from './CompareView';
import { IDLE_SLOT, emptyPlaygroundConfig, type PlaygroundConfig, type SlotState } from './types';

// Config and prompt editing have their own tests; stub them to keep this about the compare wiring.
vi.mock('./ConfigStrip', () => ({
  ConfigStrip: ({ config }: { config: PlaygroundConfig }) => <div data-testid="strip">{config.model}</div>,
}));
vi.mock('./PromptPanel', () => ({
  PromptPanel: ({ config, onDraft, generating }: { config: PlaygroundConfig; onDraft: () => void; generating: boolean }) => (
    <div data-testid="prompt">
      <span>{config.prompt}</span>
      <button type="button" onClick={onDraft}>
        draft {config.model}
      </button>
      {generating && <span>generating {config.model}</span>}
    </div>
  ),
}));

const cfg = (over: Partial<PlaygroundConfig> = {}): PlaygroundConfig => ({
  ...emptyPlaygroundConfig(),
  provider: 'p',
  ...over,
});
const done = (response: string, over: Partial<SlotState['result'] & object> = {}): SlotState => ({
  ...IDLE_SLOT,
  result: { success: true, response, ...over },
});

function setup(props: Partial<Parameters<typeof CompareView>[0]> = {}) {
  const handlers = {
    onConfigAChange: vi.fn(),
    onConfigBChange: vi.fn(),
    onRunA: vi.fn(),
    onRunB: vi.fn(),
    onDraftA: vi.fn(),
    onDraftB: vi.fn(),
    ledger: { entries: [], onRestore: vi.fn(), onSaveAsTemplate: vi.fn() },
  };
  const view = render(
    <TooltipProvider>
      <CompareView
        agents={[]}
        providers={[]}
        configA={cfg({ model: 'model-a', prompt: 'prompt A' })}
        configB={cfg({ model: 'model-b', prompt: 'prompt B' })}
        slotA={IDLE_SLOT}
        slotB={IDLE_SLOT}
        {...handlers}
        {...props}
      />
    </TooltipProvider>,
  );
  return { ...handlers, ...view };
}

const diffSwitch = () => screen.getByRole('switch', { name: 'Toggle diff responses' });
const spanWith = (text: string) => screen.getByText(text, { selector: 'span' });

beforeEach(() => vi.clearAllMocks());

describe('CompareView columns', () => {
  it('renders both columns with their own config, prompt and idle response', () => {
    setup();
    expect(screen.getAllByTestId('strip').map((n) => n.textContent)).toEqual(['model-a', 'model-b']);
    expect(screen.getByText('prompt A')).toBeVisible();
    expect(screen.getByText('prompt B')).toBeVisible();
    expect(screen.getAllByText('Run a prompt to see the response here.')).toHaveLength(2);
    expect(screen.getByText('No runs yet — completed runs are recorded here.')).toBeVisible();
  });

  it('runs each column on its own and never the other one', () => {
    const { onRunA, onRunB } = setup();
    fireEvent.click(screen.getByRole('button', { name: 'Run A' }));
    expect(onRunA).toHaveBeenCalledTimes(1);
    expect(onRunB).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Run B' }));
    expect(onRunB).toHaveBeenCalledTimes(1);
    expect(onRunA).toHaveBeenCalledTimes(1);
  });

  it('disables only the column that is running', () => {
    setup({ slotA: { ...IDLE_SLOT, running: true } });
    expect(screen.getByRole('button', { name: 'Run A' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Run B' })).toBeEnabled();
    expect(screen.getByText('Running…')).toBeVisible();
  });

  it('routes draft clicks and generating state per column', () => {
    const { onDraftA, onDraftB } = setup({ slotB: { ...IDLE_SLOT, generating: true } });
    fireEvent.click(screen.getByRole('button', { name: 'draft model-b' }));
    expect(onDraftB).toHaveBeenCalledTimes(1);
    expect(onDraftA).not.toHaveBeenCalled();
    expect(screen.getByText('generating model-b')).toBeVisible();
    expect(screen.queryByText('generating model-a')).toBeNull();
  });

  it('shows an error only in the column whose run failed', () => {
    setup({
      slotA: done('fine answer'),
      slotB: { ...IDLE_SLOT, result: { success: false, error: 'provider exploded' } },
    });
    expect(screen.getByText('provider exploded')).toBeVisible();
    expect(screen.getAllByText('provider exploded')).toHaveLength(1);
    expect(screen.getByText('fine answer')).toBeVisible();
  });

  it('falls back to "Run failed" for a failure without a message', () => {
    setup({ slotA: { ...IDLE_SLOT, result: { success: false } } });
    expect(screen.getByText('Run failed')).toBeVisible();
  });
});

describe('CompareView diff', () => {
  const bothDone = () => ({ slotA: done('the quick brown fox'), slotB: done('the slow brown dog') });

  it('marks removed words on A and added words on B when both succeed', () => {
    setup(bothDone());
    expect(spanWith('quick').className).toContain('bg-destructive-tint');
    expect(spanWith('fox').className).toContain('bg-destructive-tint');
    expect(spanWith('slow').className).toContain('bg-good-tint');
    expect(spanWith('dog').className).toContain('bg-good-tint');
    expect(diffSwitch()).toHaveAttribute('aria-checked', 'true');
  });

  it('does not mark identical outputs', () => {
    const { container } = setup({ slotA: done('same text'), slotB: done('same text') });
    expect(container.querySelector('.bg-good-tint')).toBeNull();
    expect(container.querySelector('.bg-destructive-tint')).toBeNull();
    expect(screen.getAllByText('same text')).toHaveLength(2);
  });

  it('removes the marks when the diff switch is turned off, and restores them', () => {
    const { container } = setup(bothDone());
    fireEvent.click(diffSwitch());
    expect(diffSwitch()).toHaveAttribute('aria-checked', 'false');
    expect(container.querySelector('.bg-good-tint')).toBeNull();
    expect(container.querySelector('.bg-destructive-tint')).toBeNull();
    expect(screen.getByText('the quick brown fox')).toBeVisible();
    fireEvent.click(diffSwitch());
    expect(container.querySelector('.bg-good-tint')).not.toBeNull();
  });

  it('toggles the diff from the keyboard shortcut', () => {
    setup(bothDone());
    fireEvent.keyDown(window, { key: 'd', ctrlKey: true, shiftKey: true });
    expect(diffSwitch()).toHaveAttribute('aria-checked', 'false');
    fireEvent.keyDown(window, { key: 'd', ctrlKey: true, shiftKey: true });
    expect(diffSwitch()).toHaveAttribute('aria-checked', 'true');
  });

  it.each([
    ['A failed', { slotA: { ...IDLE_SLOT, result: { success: false, error: 'bad' } }, slotB: done('b ok') }],
    ['B failed', { slotA: done('a ok'), slotB: { ...IDLE_SLOT, result: { success: false, error: 'bad' } } }],
    ['A still idle', { slotA: IDLE_SLOT, slotB: done('b ok') }],
    ['A has an empty response', { slotA: done(''), slotB: done('b ok') }],
  ])('does not diff when %s', (_name, slots) => {
    const { container } = setup(slots as Partial<Parameters<typeof CompareView>[0]>);
    expect(container.querySelector('.bg-good-tint')).toBeNull();
    expect(container.querySelector('.bg-destructive-tint')).toBeNull();
  });
});

describe('CompareView copy, swap and labels', () => {
  it('copies A into B as a fresh object and leaves A alone', () => {
    const configA = cfg({ model: 'model-a', prompt: 'prompt A' });
    const { onConfigAChange, onConfigBChange } = setup({ configA });
    fireEvent.click(screen.getByRole('button', { name: 'Copy A to B' }));
    expect(onConfigBChange).toHaveBeenCalledTimes(1);
    const copied = onConfigBChange.mock.calls[0][0];
    expect(copied).toEqual(configA);
    expect(copied).not.toBe(configA);
    expect(onConfigAChange).not.toHaveBeenCalled();
  });

  it('swaps the configs and the labels', () => {
    const configA = cfg({ model: 'model-a' });
    const configB = cfg({ model: 'model-b' });
    const { onConfigAChange, onConfigBChange } = setup({ configA, configB });
    fireEvent.click(screen.getByRole('button', { name: 'Swap A and B' }));
    expect(onConfigAChange).toHaveBeenCalledWith(configB);
    expect(onConfigBChange).toHaveBeenCalledWith(configA);
    const labels = screen.getAllByRole('button', { name: /Baseline|Challenger/ }).map((b) => b.textContent);
    expect(labels).toEqual(['Challenger', 'Baseline']);
  });

  it('runs copy and swap from their keyboard shortcuts', () => {
    const { onConfigAChange, onConfigBChange } = setup();
    fireEvent.keyDown(window, { key: 'c', ctrlKey: true, shiftKey: true });
    expect(onConfigBChange).toHaveBeenCalledTimes(1);
    expect(onConfigAChange).not.toHaveBeenCalled();
    fireEvent.keyDown(window, { key: 'x', ctrlKey: true, shiftKey: true });
    expect(onConfigAChange).toHaveBeenCalledTimes(1);
    expect(onConfigBChange).toHaveBeenCalledTimes(2);
  });

  it('ignores the shortcut without the shift modifier', () => {
    const { onConfigBChange } = setup();
    fireEvent.keyDown(window, { key: 'c', ctrlKey: true });
    expect(onConfigBChange).not.toHaveBeenCalled();
  });

  const startEdit = (name: string) => {
    fireEvent.click(screen.getByRole('button', { name }));
    return screen.getByLabelText(/Label for column/) as HTMLInputElement;
  };

  it('renames a column on Enter, trimming the text', () => {
    setup();
    const input = startEdit('Baseline');
    fireEvent.change(input, { target: { value: '  Prod  ' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(screen.getByRole('button', { name: 'Prod' })).toBeVisible();
    expect(screen.queryByLabelText(/Label for column/)).toBeNull();
  });

  it('keeps the old label when the new one is blank', () => {
    setup();
    const input = startEdit('Challenger');
    fireEvent.change(input, { target: { value: '   ' } });
    fireEvent.blur(input);
    expect(screen.getByRole('button', { name: 'Challenger' })).toBeVisible();
  });

  it('discards the edit on Escape', () => {
    setup();
    const input = startEdit('Baseline');
    fireEvent.change(input, { target: { value: 'Nope' } });
    fireEvent.keyDown(input, { key: 'Escape' });
    expect(screen.getByRole('button', { name: 'Baseline' })).toBeVisible();
    expect(screen.queryByRole('button', { name: 'Nope' })).toBeNull();
  });
});

describe('CompareView ledger', () => {
  it('renders the shared ledger and restores the clicked entry', () => {
    const onRestore = vi.fn();
    const entry = { id: 'e1', ranAt: 0, status: 'ok' as const, model: 'gpt-x', tokens: 42, config: cfg({ model: 'gpt-x' }) };
    setup({ ledger: { entries: [entry], onRestore, onSaveAsTemplate: vi.fn() } });
    const row = screen.getByText('gpt-x').closest('[role="button"]') as HTMLElement;
    expect(within(row).getByText('42 tok')).toBeVisible();
    fireEvent.click(row);
    expect(onRestore).toHaveBeenCalledWith(entry);
  });
});
