// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { OutputsCard } from './OutputsCard';

const artifacts = [
  { name: 'A1', title: 'Report', artifact_type: 'document' },
  { name: 'A2', title: 'Chart', artifact_type: 'document' },
] as never;

beforeEach(() => window.sessionStorage.clear());
afterEach(cleanup);

describe('OutputsCard', () => {
  it('is collapsed by default and expands by keyboard-reachable button', async () => {
    const user = userEvent.setup();
    render(<OutputsCard artifacts={artifacts} onOpenArtifact={vi.fn()} />);
    const toggle = screen.getByRole('button', { name: 'Outputs, 2 files' });
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByText('Report')).not.toBeInTheDocument();
    toggle.focus();
    await user.keyboard('{Enter}');
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByText('Report')).toBeInTheDocument();
  });

  it('remembers the expanded state for the session', async () => {
    const user = userEvent.setup();
    const first = render(<OutputsCard artifacts={artifacts} onOpenArtifact={vi.fn()} />);
    await user.click(screen.getByRole('button', { name: /Outputs/ }));
    first.unmount();
    render(<OutputsCard artifacts={artifacts} onOpenArtifact={vi.fn()} />);
    expect(screen.getByText('Chart')).toBeInTheDocument();
  });
});
