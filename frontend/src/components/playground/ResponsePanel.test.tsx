// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ResponsePanel } from './ResponsePanel';
import { IDLE_SLOT, type SlotState } from './types';

const slot = (over: Partial<SlotState>): SlotState => ({ ...IDLE_SLOT, ...over });

describe('ResponsePanel', () => {
  it('shows the idle placeholder and no status readout', () => {
    render(<ResponsePanel title="Response" state={IDLE_SLOT} />);
    expect(screen.getByText('Response')).toBeVisible();
    expect(screen.getByText('Run a prompt to see the response here.')).toBeVisible();
    expect(screen.queryByText(/^ok/)).toBeNull();
  });

  it('shows the loading state while running with no result', () => {
    render(<ResponsePanel title="R" state={slot({ running: true })} />);
    expect(screen.getAllByText('Running…').length).toBeGreaterThan(0);
    expect(screen.getByText('running')).toBeVisible();
  });

  it('keeps the previous response visible while re-running', () => {
    render(<ResponsePanel title="R" state={slot({ running: true, result: { success: true, response: 'old answer' } })} />);
    expect(screen.getByText('old answer')).toBeVisible();
    expect(screen.getByText('running')).toBeVisible();
  });

  it('renders success text with latency, token and cost chips', () => {
    render(
      <ResponsePanel
        title="R"
        state={slot({ result: { success: true, response: 'The answer', latencyMs: 1234, inputTokens: 10, outputTokens: 5, cost: 0.00123 } })}
      />,
    );
    expect(screen.getByText('The answer')).toBeVisible();
    expect(screen.getByText('ok · 1.23s · 15 tok · $0.001230')).toBeVisible();
  });

  it('formats cost >= $1 with two decimals', () => {
    render(<ResponsePanel title="R" state={slot({ result: { success: true, response: 'x', cost: 2.5 } })} />);
    expect(screen.getByText('ok · $2.50')).toBeVisible();
  });

  it('omits missing telemetry segments but keeps a zero cost', () => {
    const { rerender } = render(<ResponsePanel title="R" state={slot({ result: { success: true, response: 'x' } })} />);
    expect(screen.getByText('ok')).toBeVisible();
    rerender(<ResponsePanel title="R" state={slot({ result: { success: true, response: 'x', cost: 0, inputTokens: 0, outputTokens: 0 } })} />);
    expect(screen.getByText('ok · $0.00')).toBeVisible();
  });

  it('renders a failure outcome as held with the raw error payload', () => {
    render(<ResponsePanel title="R" state={slot({ result: { success: false, error: 'Provider 500: boom' } })} />);
    expect(screen.getByText('held')).toBeVisible();
    expect(screen.getByText('Provider 500: boom').tagName).toBe('PRE');
  });

  it('falls back to "Run failed" when the failure has no message', () => {
    render(<ResponsePanel title="R" state={slot({ result: { success: false } })} />);
    expect(screen.getByText('Run failed')).toBeVisible();
  });

  it('does not render the response text for a failed outcome', () => {
    render(<ResponsePanel title="R" state={slot({ result: { success: false, response: 'partial', error: 'e' } })} />);
    expect(screen.queryByText('partial')).toBeNull();
  });

  it('shows evaluating, then a passing / failing evaluation with reasoning', () => {
    const base = { result: { success: true, response: 'x' } };
    const { rerender } = render(<ResponsePanel title="R" state={slot({ ...base, evaluating: true })} />);
    expect(screen.getByText(/evaluating…/)).toBeVisible();
    rerender(<ResponsePanel title="R" state={slot({ ...base, evaluation: { passed: true, reasoning: 'covers all points' } as never })} />);
    expect(screen.getByText('pass · covers all points')).toBeVisible();
    rerender(<ResponsePanel title="R" state={slot({ ...base, evaluation: { passed: false, reasoning: 'missing cite' } as never })} />);
    expect(screen.getByText('fail · missing cite')).toBeVisible();
  });

  it('renders diff segments with added/removed highlighting instead of plain text', () => {
    const { container } = render(
      <ResponsePanel
        title="R"
        state={slot({ result: { success: true, response: 'ignored plain' } })}
        diffSegments={[
          { text: 'same ', type: 'unchanged' },
          { text: 'new ', type: 'added' },
          { text: 'gone', type: 'removed' },
        ]}
      />,
    );
    expect(screen.queryByText('ignored plain')).toBeNull();
    expect(screen.getByText('new').className).toContain('bg-good-tint');
    expect(screen.getByText('gone').className).toContain('bg-destructive-tint');
    expect(screen.getByText('same').className).toBe('');
    expect(container.querySelectorAll('span.bg-good-tint')).toHaveLength(1);
  });

  it('ignores diff segments for failed outcomes', () => {
    render(
      <ResponsePanel title="R" state={slot({ result: { success: false, error: 'bad' } })} diffSegments={[{ text: 'seg', type: 'added' }]} />,
    );
    expect(screen.getByText('bad')).toBeVisible();
    expect(screen.queryByText('seg')).toBeNull();
  });

  describe('per-column run action', () => {
    it('renders only when both runLabel and onRun are given, and fires onRun', () => {
      const onRun = vi.fn();
      const { rerender } = render(<ResponsePanel title="R" state={IDLE_SLOT} runLabel="Run A" />);
      expect(screen.queryByRole('button', { name: 'Run A' })).toBeNull();
      rerender(<ResponsePanel title="R" state={IDLE_SLOT} onRun={onRun} />);
      expect(screen.queryByRole('button')).toBeNull();
      rerender(<ResponsePanel title="R" state={IDLE_SLOT} runLabel="Run A" onRun={onRun} />);
      fireEvent.click(screen.getByRole('button', { name: 'Run A' }));
      expect(onRun).toHaveBeenCalledTimes(1);
    });

    it('is disabled while the slot is running', () => {
      const onRun = vi.fn();
      render(<ResponsePanel title="R" state={slot({ running: true })} runLabel="Run A" onRun={onRun} />);
      const btn = screen.getByRole('button', { name: 'Run A' });
      expect(btn).toBeDisabled();
      fireEvent.click(btn);
      expect(onRun).not.toHaveBeenCalled();
    });
  });
});
