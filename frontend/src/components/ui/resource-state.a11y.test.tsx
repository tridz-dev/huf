// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { ErrorState } from './resource-state';

describe('ErrorState heading', () => {
  it('is a level-2 heading so it never skips a level under the page h1', () => {
    render(<ErrorState title="Could not load" />);
    expect(screen.getByRole('heading', { name: 'Could not load', level: 2 })).toBeTruthy();
    expect(screen.queryByRole('heading', { level: 3 })).toBeNull();
  });
});
