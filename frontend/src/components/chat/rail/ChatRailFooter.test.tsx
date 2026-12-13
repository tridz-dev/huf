// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ChatRailFooter } from './ChatRailFooter';

const navigate = vi.fn();
vi.mock('react-router-dom', async (orig) => ({ ...(await orig<typeof import('react-router-dom')>()), useNavigate: () => navigate }));
vi.mock('@/contexts/UserContext', () => ({
  useUser: () => ({ user: { name: 'u', full_name: 'User One' }, isLoading: false, logout: vi.fn() }),
}));

afterEach(cleanup);

describe('ChatRailFooter menu', () => {
  it('offers Trash and routes to /chat/trash', async () => {
    render(<MemoryRouter><ChatRailFooter /></MemoryRouter>);
    fireEvent.pointerDown(screen.getByText('User One'), { button: 0, ctrlKey: false, pointerType: 'mouse' });
    fireEvent.keyDown(screen.getByText('User One').closest('button')!, { key: 'Enter' });
    fireEvent.click(await screen.findByText('Trash'));
    expect(navigate).toHaveBeenCalledWith('/chat/trash');
  });
});
