// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { ReactNode } from 'react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { PlaygroundShell } from './PlaygroundShell';
import { PlaygroundView } from './PlaygroundView';
import { IDLE_SLOT, emptyPlaygroundConfig, type PlaygroundMode } from './types';

const perms = vi.hoisted(() => ({ hasCapability: vi.fn() }));
vi.mock('@/contexts/PermissionsContext', () => ({ usePermissions: () => perms }));
// The frame needs a sidebar provider for its trigger; the shell wiring is what is under test.
vi.mock('@/layouts/WorkSurfaceFrame', () => ({
  WorkSurfaceFrame: ({ title, actions, children }: { title: string; actions: ReactNode; children: ReactNode }) => (
    <div>
      <h1>{title}</h1>
      <div data-testid="actions">{actions}</div>
      {children}
    </div>
  ),
}));
vi.mock('./ConfigStrip', () => ({ ConfigStrip: () => <div data-testid="config-strip" /> }));
vi.mock('./PromptPanel', () => ({
  PromptPanel: ({ generating }: { generating: boolean }) => <div data-testid="prompt-panel" data-generating={String(generating)} />,
}));
vi.mock('./ResponsePanel', () => ({
  ResponsePanel: ({ title }: { title: string }) => <div data-testid="response-panel">{title}</div>,
}));
vi.mock('./TraceRail', () => ({
  TraceRail: ({ agentRunId }: { agentRunId?: string }) => <div data-testid="trace-rail">{agentRunId ?? 'none'}</div>,
}));

function setup(over: Partial<Parameters<typeof PlaygroundShell>[0]> = {}) {
  const props = {
    mode: 'playground' as PlaygroundMode,
    onModeChange: vi.fn(),
    onRun: vi.fn(),
    running: false,
    canSaveTemplate: true,
    onLoadTemplate: vi.fn(),
    onSaveTemplate: vi.fn(),
    ...over,
  };
  render(
    <MemoryRouter>
      <PlaygroundShell {...props}>
        <div data-testid="body">body for {props.mode}</div>
      </PlaygroundShell>
    </MemoryRouter>,
  );
  return props;
}

beforeEach(() => {
  vi.clearAllMocks();
  perms.hasCapability.mockReturnValue(true);
});

describe('PlaygroundShell tabs', () => {
  it('shows the three tabs with the current mode selected', () => {
    setup({ mode: 'compare' });
    expect(screen.getAllByRole('tab').map((t) => t.textContent)).toEqual(['Playground', 'Compare', 'Decision']);
    expect(screen.getByRole('tab', { name: 'Compare' })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByRole('tab', { name: 'Playground' })).toHaveAttribute('aria-selected', 'false');
  });

  it('hides the Decision tab without the decision.run capability', () => {
    perms.hasCapability.mockImplementation((cap: string) => cap !== 'decision.run');
    setup();
    expect(perms.hasCapability).toHaveBeenCalledWith('decision.run');
    expect(screen.queryByRole('tab', { name: 'Decision' })).toBeNull();
    expect(screen.getAllByRole('tab')).toHaveLength(2);
  });

  it.each([
    ['playground', 'Compare', 'compare'],
    ['compare', 'Decision', 'decision'],
    ['decision', 'Playground', 'playground'],
  ])('switching from %s to the %s tab reports %s', (mode, label, expected) => {
    const { onModeChange } = setup({ mode: mode as PlaygroundMode });
    fireEvent.mouseDown(screen.getByRole('tab', { name: label }), { button: 0 });
    expect(onModeChange).toHaveBeenCalledWith(expected);
  });

  it('does not report a change when the active tab is clicked again', () => {
    const { onModeChange } = setup({ mode: 'compare' });
    fireEvent.mouseDown(screen.getByRole('tab', { name: 'Compare' }), { button: 0 });
    expect(onModeChange).not.toHaveBeenCalled();
  });

  it('mounts the children once, inside the active mode only', () => {
    setup({ mode: 'decision' });
    expect(screen.getAllByTestId('body')).toHaveLength(1);
    expect(screen.getByTestId('body')).toHaveTextContent('body for decision');
  });
});

describe('PlaygroundShell run button', () => {
  it.each([
    ['playground', 'Run'],
    ['decision', 'Run'],
    ['compare', 'Run both'],
  ])('is labelled for %s mode', (mode, label) => {
    setup({ mode: mode as PlaygroundMode });
    expect(screen.getByRole('button', { name: label })).toBeEnabled();
  });

  it('calls onRun on click', () => {
    const { onRun } = setup();
    fireEvent.click(screen.getByRole('button', { name: 'Run' }));
    expect(onRun).toHaveBeenCalledTimes(1);
  });

  it('is disabled and says Running while a run is in flight', () => {
    const { onRun } = setup({ running: true, mode: 'compare' });
    const button = screen.getByRole('button', { name: 'Running' });
    expect(button).toBeDisabled();
    fireEvent.click(button);
    expect(onRun).not.toHaveBeenCalled();
    expect(screen.queryByRole('button', { name: 'Run both' })).toBeNull();
  });
});

describe('PlaygroundShell templates menu', () => {
  it('loads and saves through the menu items', async () => {
    const user = userEvent.setup();
    const { onLoadTemplate, onSaveTemplate } = setup();
    await user.click(screen.getByRole('button', { name: /Templates/ }));
    await user.click(await screen.findByRole('menuitem', { name: 'Load template…' }));
    expect(onLoadTemplate).toHaveBeenCalledTimes(1);
    await user.click(screen.getByRole('button', { name: /Templates/ }));
    await user.click(await screen.findByRole('menuitem', { name: 'Save current as template' }));
    expect(onSaveTemplate).toHaveBeenCalledTimes(1);
  });

  it('disables Save when there is nothing to save', async () => {
    const user = userEvent.setup();
    const { onSaveTemplate } = setup({ canSaveTemplate: false });
    await user.click(screen.getByRole('button', { name: /Templates/ }));
    const save = await screen.findByRole('menuitem', { name: 'Save current as template' });
    expect(save).toHaveAttribute('aria-disabled', 'true');
    await user.click(save);
    expect(onSaveTemplate).not.toHaveBeenCalled();
  });

  it('links to the template manager', async () => {
    const user = userEvent.setup();
    setup();
    await user.click(screen.getByRole('button', { name: /Templates/ }));
    expect(await screen.findByRole('menuitem', { name: 'Manage templates' })).toHaveAttribute('href', '/prompts');
  });
});

describe('PlaygroundView', () => {
  const view = (slot = IDLE_SLOT, entries: never[] = []) =>
    render(
      <PlaygroundView
        agents={[]}
        providers={[]}
        config={emptyPlaygroundConfig()}
        onConfigChange={vi.fn()}
        slot={slot}
        onDraft={vi.fn()}
        ledger={{ entries, onRestore: vi.fn(), onSaveAsTemplate: vi.fn() }}
      />,
    );

  it('wires the single bench: config, prompt, one response, trace rail and an empty ledger', () => {
    view();
    expect(screen.getByTestId('config-strip')).toBeVisible();
    expect(screen.getByTestId('prompt-panel')).toBeVisible();
    expect(screen.getAllByTestId('response-panel')).toHaveLength(1);
    expect(screen.getByTestId('response-panel')).toHaveTextContent('Response');
    expect(screen.getByTestId('trace-rail')).toHaveTextContent('none');
    expect(screen.getByText('No runs yet — completed runs are recorded here.')).toBeVisible();
  });

  it('hands the agent run id of the result to the trace rail and the generating flag to the prompt', () => {
    view({ ...IDLE_SLOT, generating: true, result: { success: true, response: 'x', agentRunId: 'run-7' } });
    expect(screen.getByTestId('trace-rail')).toHaveTextContent('run-7');
    expect(screen.getByTestId('prompt-panel')).toHaveAttribute('data-generating', 'true');
  });
});
