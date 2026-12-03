// @vitest-environment jsdom
import '@testing-library/jest-dom/vitest';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { RunStatusBanner } from './RunStatusBanner';
import type { FlowRunDetail } from '@/services/flowApi';

afterEach(cleanup);

const waiting = { status: 'Waiting Timer', stale: false, flow_name: 'Orders', waiting: { resume_at: '2030-01-31T09:00:00' } } as unknown as FlowRunDetail;

function openConfirm(onContinue = vi.fn()) {
  render(<RunStatusBanner run={waiting} canManage onStop={vi.fn()} onCancel={vi.fn()} onContinue={onContinue} />);
  fireEvent.click(screen.getByTestId('flow-run-continue'));
  return onContinue;
}

describe('Continue now confirmation', () => {
  it('is a real dialog with an accessible name and description', () => {
    openConfirm();
    const dialog = screen.getByRole('alertdialog', { name: 'Continue now?' });
    expect(dialog).toHaveAccessibleDescription('The flow skips the rest of the wait.');
  });

  it('Escape cancels without continuing', () => {
    const onContinue = openConfirm();
    fireEvent.keyDown(screen.getByRole('alertdialog'), { key: 'Escape' });
    expect(screen.queryByRole('alertdialog')).toBeNull();
    expect(onContinue).not.toHaveBeenCalled();
  });

  it('confirming continues the run', () => {
    const onContinue = openConfirm();
    fireEvent.click(screen.getByTestId('flow-run-mark-failed-confirm'));
    expect(onContinue).toHaveBeenCalledTimes(1);
  });
});
