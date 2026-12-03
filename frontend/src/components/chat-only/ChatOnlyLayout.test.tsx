// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ChatOnlyLayout } from './ChatOnlyLayout';

vi.mock('./ChatHeader', () => ({ ChatHeader: () => <button>hdr</button> }));

describe('ChatOnlyLayout skip link', () => {
  it('has a first skip link pointing at a focusable main', () => {
    render(<ChatOnlyLayout><div>x</div></ChatOnlyLayout>);
    const link = screen.getByRole('link', { name: /skip to main/i });
    const main = screen.getByRole('main');
    expect(link.getAttribute('href')).toBe(`#${main.id}`);
    expect(main.tabIndex).toBe(-1);
  });
});
