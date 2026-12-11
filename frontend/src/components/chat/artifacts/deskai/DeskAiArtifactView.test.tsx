// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { readFileSync, readdirSync } from 'node:fs';
import { join } from 'node:path';
import { DeskAiArtifactView, DeskAiNotice, FOCUS_INSET } from './DeskAiArtifactView';

afterEach(cleanup);

const target = { doctype: 'Studio Page', docname: 'claims', revision: 'r1' };
const base = { version: 1, id: 'a1', conversation: 'c1', target };
const view = (payload: object, conversation = 'c1', onRetry?: () => void) =>
  render(<DeskAiArtifactView content={JSON.stringify(payload)} conversation={conversation} onRetry={onRetry} />);

describe('DeskAiArtifactView', () => {
  it('shows a draft diff with before and after and a stale marker', () => {
    view({ ...base, kind: 'draft_diff', state: 'stale', changes: [{ label: 'Heading', before: 'Old', after: 'New' }] });
    expect(screen.getByText('Before')).toBeTruthy();
    expect(screen.getByText('Old')).toBeTruthy();
    expect(screen.getByText('New')).toBeTruthy();
    expect(screen.getByText(/Stale/)).toBeTruthy();
    expect(screen.getByRole('link', { name: /Review in Desk/ }).getAttribute('rel')).toContain('noopener');
  });

  it('draws model markup as inert text', () => {
    const { container } = view({
      ...base,
      kind: 'record',
      fields: [{ label: 'Note', value: '<img src=x onerror=alert(1)><script>boom()</script>' }],
    });
    expect(container.querySelector('img, script')).toBeNull();
    expect(container.textContent).toContain('<script>boom()</script>');
  });

  it('renders a report table, and an empty state without rows', () => {
    const { unmount } = view({ ...base, kind: 'report_result', columns: ['name'], rows: [['WC-1']] });
    expect(screen.getByRole('columnheader', { name: 'name' })).toBeTruthy();
    expect(screen.getByText('WC-1')).toBeTruthy();
    unmount();
    view({ ...base, kind: 'report_result', columns: ['name'], rows: [] });
    expect(screen.getByTestId('deskai-canvas-empty')).toBeTruthy();
  });

  it('puts a Studio preview in an isolated sandboxed iframe', () => {
    const { container } = view({ ...base, kind: 'studio_preview', url: '/dev/claims/queue' });
    const frame = container.querySelector('iframe') as HTMLIFrameElement;
    expect(frame.getAttribute('sandbox')).toBe('allow-scripts');
    expect(frame.getAttribute('src')).toBe('/dev/claims/queue');
    expect(frame.getAttribute('referrerpolicy')).toBe('no-referrer');
    expect(screen.getByTestId('deskai-preview-loading')).toBeTruthy();
    fireEvent.load(frame);
    expect(screen.queryByTestId('deskai-preview-loading')).toBeNull();
  });

  it('refuses a preview that leaves the site', () => {
    const { container } = view({ ...base, kind: 'studio_preview', url: 'https://evil.test/dev/x' });
    expect(container.querySelector('iframe')).toBeNull();
    expect(screen.getByRole('alert').textContent).toContain('cannot be shown');
  });

  it('shows a permission-denied state for policy errors and offers retry only when retryable', () => {
    const retry = vi.fn();
    const payload = { version: 1, id: 'e', conversation: 'c1', kind: 'error', code: 'developer_mode_off', message: 'Developer mode is off' };
    const { unmount } = view(payload, 'c1', retry);
    expect(screen.getByTestId('deskai-canvas-denied').textContent).toContain('Developer mode is off');
    expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull();
    unmount();
    view({ ...payload, code: 'timeout', message: 'Timed out', retryable: true }, 'c1', retry);
    expect(screen.getByTestId('deskai-canvas-error')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(retry).toHaveBeenCalled();
  });

  it('refuses an artifact bound to another conversation', () => {
    view({ ...base, kind: 'record', fields: [{ label: 'a', value: 1 }] }, 'other');
    expect(screen.getByTestId('deskai-canvas-denied')).toBeTruthy();
    expect(screen.queryByText('a')).toBeNull();
  });

  it('rejects unrecognized fields as an error state', () => {
    view({ ...base, kind: 'record', fields: [{ label: 'a', value: 1 }], extra: 1 });
    expect(screen.getByTestId('deskai-canvas-error')).toBeTruthy();
  });

  it('notices have accessible roles and 44px controls', () => {
    const { unmount } = render(<DeskAiNotice variant="loading" title="Loading canvas" />);
    expect(screen.getByRole('status')).toBeTruthy();
    unmount();
    render(<DeskAiNotice variant="error" title="Oops" onRetry={() => {}} />);
    expect(screen.getByRole('button', { name: 'Try again' }).className).toContain('min-h-11');
  });

  it('puts Try again beside the message in one row on desktop widths', () => {
    view({ version: 1, id: 'e', conversation: 'c1', kind: 'error', code: 'timeout', message: 'Timed out', retryable: true }, 'c1', () => {});
    const button = screen.getByRole('button', { name: 'Try again' });
    const row = button.parentElement as HTMLElement;
    expect(row.className).toContain('sm:flex-row');
    expect(row.textContent).toContain('Timed out');
  });

  it('keeps focus rings inside the control so the header cannot clip them', () => {
    expect(FOCUS_INSET).toContain('ring-inset');
  });

  it('never writes model content as HTML: a sandboxed iframe, text nodes, and no innerHTML in the canvas source', () => {
    const { container } = view({ ...base, kind: 'studio_preview', url: '/dev/claims/queue', title: '<b>x</b>' });
    const frame = container.querySelector('iframe') as HTMLIFrameElement;
    expect(frame.hasAttribute('sandbox')).toBe(true);
    expect(frame.getAttribute('sandbox')).not.toContain('allow-same-origin');
    expect(frame.hasAttribute('srcdoc')).toBe(false);
    expect(container.querySelector('b')).toBeNull();
    const dir = __dirname;
    for (const file of readdirSync(dir).filter((f) => /\.tsx?$/.test(f) && !f.includes('.test.'))) {
      expect(readFileSync(join(dir, file), 'utf8'), file).not.toMatch(/innerHTML|dangerouslySetInnerHTML|srcDoc|outerHTML|insertAdjacentHTML/);
    }
  });
});
