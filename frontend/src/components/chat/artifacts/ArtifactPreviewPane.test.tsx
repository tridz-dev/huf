// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';

afterEach(cleanup);

let impl: (n: string) => Promise<unknown> = () => Promise.resolve(null);
vi.mock('@/services/artifactApi', () => ({ getArtifact: (n: string) => impl(n) }));
vi.mock('@/components/chat/ArtifactsPanel', () => ({ isDocumentType: () => false }));
vi.mock('@/components/chat/DocumentPreview', () => ({ DocumentPreview: () => null }));
vi.mock('@/components/chat/ArtifactRenderer', () => ({ ArtifactRenderer: () => null }));

import { ArtifactPreviewPane } from './ArtifactPreviewPane';

const target = { doctype: 'Studio Page', docname: 'claims', revision: 'r1' };
const body = (kind: string, extra: object = {}) => JSON.stringify({ version: 1, id: 'a', conversation: 'c', kind, target, ...extra });
const show = (mode: 'pane' | 'sheet' = 'pane') =>
  render(
    <ArtifactPreviewPane
      mode={mode}
      artifact={{ name: 'a1', title: 'Item', artifact_type: 'text' }}
      onClose={() => {}}
      width={400}
      onWidthChange={() => {}}
      artifacts={[]}
      onSelectArtifact={() => {}}
    />
  );

describe('ArtifactPreviewPane header', () => {
  it.each([
    ['draft_diff', { state: 'pending', changes: [{ label: 'a', before: 'b', after: 'c' }] }, 'Draft diff'],
    ['record', { fields: [{ label: 'a', value: 1 }] }, 'Record'],
    ['report_result', { columns: ['a'], rows: [['x']] }, 'Report result'],
    ['studio_preview', { url: '/dev/x' }, 'Studio preview'],
    ['error', { code: 'timeout', message: 'm' }, 'Error'],
  ])('badges a %s item with its real kind, never TEXT', async (kind, extra, label) => {
    impl = () => Promise.resolve({ name: 'a1', artifact_type: 'text', content: body(kind, extra), conversation: 'c' });
    show();
    expect((await screen.findByText(label, { selector: '[data-testid="canvas-kind-badge"]' })).textContent).toBe(label);
    expect(screen.getByTestId('canvas-kind-badge').textContent).not.toMatch(/text/i);
  });

  it('badges a load failure as Error', async () => {
    impl = () => Promise.reject(new Error('boom'));
    show();
    expect((await screen.findByText('Error', { selector: '[data-testid="canvas-kind-badge"]' })).textContent).toBe('Error');
  });

  it('badges a denied load as No access, not Error', async () => {
    impl = () => Promise.reject(new Error('Insufficient Permission for Artifact'));
    show();
    expect((await screen.findByText('No access', { selector: '[data-testid="canvas-kind-badge"]' })).textContent).toBe('No access');
  });

  it('badges a denied error item as No access', async () => {
    impl = () => Promise.resolve({ name: 'a1', artifact_type: 'text', content: body('error', { code: 'permission_denied', message: 'm' }), conversation: 'c' });
    show();
    expect((await screen.findByText('No access', { selector: '[data-testid="canvas-kind-badge"]' })).textContent).toBe('No access');
  });

  it('gives Close and Back 44px targets at every width and inset focus rings', () => {
    impl = () => new Promise(() => {});
    show('sheet');
    for (const name of ['Close preview', 'Back to chat']) {
      const cls = screen.getByRole('button', { name }).className;
      expect(cls).toContain('min-h-11');
      expect(cls).toContain('min-w-11');
      expect(cls).not.toMatch(/md:min-[hw]-0/);
      expect(cls).toContain('ring-inset');
    }
  });
});
