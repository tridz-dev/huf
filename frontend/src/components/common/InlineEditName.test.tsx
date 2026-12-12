// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { InlineEditName } from './InlineEditName';

describe('InlineEditName heading', () => {
  it('is an h1 by default and a span when nested in a page h1', () => {
    const { unmount } = render(<InlineEditName value="Docs" onChange={() => {}} />);
    expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1);
    unmount();
    render(<h1><InlineEditName value="Docs" onChange={() => {}} nested /></h1>);
    expect(document.querySelectorAll('h1 h1')).toHaveLength(0);
    expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1);
  });
});
