// @vitest-environment jsdom
import { render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { MessageContentWithArtifacts } from './MessageContentWithArtifacts';
import type { Citation } from '@/lib/knowledge/citations';

const citations = [{ n: 1, title: 'Returns', score: 0.5, snippet: 's', source: 'S', ref: '' }] as unknown as Citation[];

function pillParent(content: string) {
  const { container } = render(<MessageContentWithArtifacts content={content} messageId="m" citations={citations} />);
  const pill = container.querySelector('[data-testid="citation-pill"]') as HTMLElement;
  expect(pill).toBeTruthy();
  return { pill, container };
}

describe('citation marker structure', () => {
  it.each([
    ['same line', 'Returns within 30 days [1].'],
    ['after a paragraph break', 'Returns within 30 days.\n\n[1]'],
    ['after a single line break', 'Returns within 30 days.\n[1]'],
  ])('renders the marker in the same paragraph as the sentence (%s)', (_n, content) => {
    const { pill, container } = pillParent(content);
    const p = pill.parentElement as HTMLElement;
    expect(p.tagName).toBe('P');
    expect(p.textContent).toContain('Returns within 30 days');
    expect(container.querySelectorAll('p')).toHaveLength(1);
  });
});
