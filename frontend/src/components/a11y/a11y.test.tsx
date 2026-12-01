// @vitest-environment jsdom
import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { LiveRegion } from './LiveRegion';
import { ProgressAnnouncer } from './ProgressAnnouncer';
import { RunError } from '@/components/flow/run/RunError';
import { TraceList } from '@/components/solutions/TraceList';

describe('LiveRegion', () => {
  it('is a polite status region, hidden visually', () => {
    render(<LiveRegion>Saved</LiveRegion>);
    const el = screen.getByRole('status');
    expect(el).toHaveAttribute('aria-live', 'polite');
    expect(el).toHaveClass('sr-only');
  });
  it('uses alert for assertive', () => {
    render(<LiveRegion politeness="assertive">Failed</LiveRegion>);
    expect(screen.getByRole('alert')).toHaveAttribute('aria-live', 'assertive');
  });
});

describe('ProgressAnnouncer', () => {
  it('announces in steps and the done text', () => {
    const { rerender } = render(<ProgressAnnouncer label="Importing" percent={3} />);
    expect(screen.getByRole('status')).toHaveTextContent('Importing: 0%');
    rerender(<ProgressAnnouncer label="Importing" percent={14} />);
    expect(screen.getByRole('status')).toHaveTextContent('Importing: 10%');
    rerender(<ProgressAnnouncer label="Importing" percent={17} />);
    expect(screen.getByRole('status')).toHaveTextContent('Importing: 10%');
    rerender(<ProgressAnnouncer label="Importing" percent={100} doneText="Import finished" />);
    expect(screen.getByRole('status')).toHaveTextContent('Import finished');
  });
});

describe('no left-border accents', () => {
  it('RunError uses a full border plus an icon', () => {
    const { container } = render(<RunError reason="Boom" canManage={false} />);
    expect(container.innerHTML).not.toMatch(/border-l-/);
    expect(container.querySelector('svg')).not.toBeNull();
  });
  it('TraceList marks kinds with an icon, not a left border', () => {
    const { container } = render(<TraceList trace={[{ k: 'win', t: 'a' }, { k: 'skip', t: 'b' }, { k: 'info', t: 'c' }]} />);
    expect(container.innerHTML).not.toMatch(/border-l-/);
    expect(container.querySelectorAll('li svg')).toHaveLength(3);
  });
});
