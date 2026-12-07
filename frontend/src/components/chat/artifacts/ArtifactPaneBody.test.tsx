// @vitest-environment jsdom
import { afterEach, describe, it, expect, vi, beforeEach } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';

afterEach(cleanup);

// Plain holder (not vi.fn): vitest's call tracking leaves rejected promises unhandled.
let impl: (n: string) => Promise<unknown> = () => Promise.resolve(null);
const calls: string[] = [];
vi.mock('@/services/artifactApi', () => ({
  getArtifact: (n: string) => {
    calls.push(n);
    return impl(n);
  },
}));
vi.mock('@/components/chat/ArtifactsPanel', () => ({
  isDocumentType: (t: string) => t === 'document' || t === 'markdown',
}));
vi.mock('@/components/chat/DocumentPreview', () => ({
  DocumentPreview: ({ artifactName }: { artifactName: string }) => (
    <div data-testid="doc-preview">{artifactName}</div>
  ),
}));
vi.mock('@/components/chat/ArtifactRenderer', () => ({
  ArtifactRenderer: ({ artifact }: { artifact: { type: string } }) => (
    <div data-testid="renderer">{artifact.type}</div>
  ),
}));

import { ArtifactPaneBody } from './ArtifactPaneBody';

describe('ArtifactPaneBody', () => {
  beforeEach(() => {
    calls.length = 0;
  });

  it.each(['document', 'markdown'])('uses DocumentPreview for %s', (t) => {
    render(<ArtifactPaneBody name="a1" artifactType={t} />);
    expect(screen.getByTestId('doc-preview').textContent).toBe('a1');
    expect(calls).toEqual([]);
  });

  it.each(['chart', 'jsx', 'mermaid', 'code', 'html'])('uses ArtifactRenderer for %s', async (t) => {
    impl = () => Promise.resolve({ name: 'a2', artifact_type: t, content: 'x', conversation: 'c' });
    render(<ArtifactPaneBody name="a2" artifactType={t} />);
    expect((await screen.findByTestId('renderer')).textContent).toBe(t);
    expect(screen.queryByTestId('doc-preview')).toBeNull();
  });

  it('draws a persisted DeskAI artifact with the typed canvas, not the generic renderer', async () => {
    const content = JSON.stringify({
      version: 1, id: 'a', conversation: 'c', kind: 'record',
      target: { doctype: 'ToDo', docname: 'T1', revision: 'r' }, fields: [{ label: 'Status', value: 'Open' }],
    });
    impl = () => Promise.resolve({ name: 'a4', artifact_type: 'text', content, conversation: 'c' });
    render(<ArtifactPaneBody name="a4" artifactType="text" />);
    expect(await screen.findByText('Open')).toBeTruthy();
    expect(screen.queryByTestId('renderer')).toBeNull();
  });

  it('shows a permission-denied state when the server refuses the artifact', async () => {
    impl = () => Promise.reject(new Error('Insufficient Permission for Artifact'));
    render(<ArtifactPaneBody name="a5" artifactType="text" />);
    const denied = await screen.findByTestId('deskai-canvas-denied');
    expect(denied.textContent).toContain('not allowed to open it');
    expect(denied.textContent).not.toContain('Insufficient Permission');
  });

  it('shows an error when loading fails', async () => {
    impl = () => Promise.reject(new Error('boom'));
    render(<ArtifactPaneBody name="a3" artifactType="chart" />);
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain('boom');
  });
});
