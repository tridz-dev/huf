// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it } from 'vitest';
import { ChatRailNav } from './ChatRailNav';

afterEach(cleanup);

describe('ChatRailNav', () => {
  it('has no placeholder Artifacts / Scheduled rows and no Trash row', () => {
    render(<MemoryRouter><ChatRailNav /></MemoryRouter>);
    for (const name of ['Artifacts', 'Scheduled', 'Trash']) expect(screen.queryByText(name)).toBeNull();
    expect(screen.getByText('New')).toBeTruthy();
    expect(screen.getByText('Projects')).toBeTruthy();
  });
});
