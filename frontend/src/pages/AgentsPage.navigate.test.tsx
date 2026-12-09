// @vitest-environment jsdom
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const navigate = vi.fn();
vi.mock('react-router-dom', async (orig) => ({
  ...(await orig<typeof import('react-router-dom')>()),
  useNavigate: () => navigate,
}));
vi.mock('@/layouts/PageFrame', () => ({ PageFrame: ({ children }: { children: React.ReactNode }) => <div>{children}</div> }));
vi.mock('@/lib/frappe-sdk', () => ({ db: {} }));
vi.mock('../contexts/PermissionsContext', () => ({
  usePermissions: () => ({ hufRole: 'Huf Admin', hasCapability: () => true }),
}));
vi.mock('../services/agentApi', () => ({
  getAgents: vi.fn().mockResolvedValue({
    items: [{ name: 'a/b?c#d', agent_name: 'a/b?c#d', provider: 'Google', model: 'm', is_system: 0 }],
    hasMore: false,
    total: 1,
  }),
}));

import { AgentsPage } from './AgentsPage';

describe('AgentsPage card navigation', () => {
  beforeEach(() => navigate.mockClear());

  it('encodes agent names containing / ? # so the route does not 404', async () => {
    render(
      <MemoryRouter>
        <AgentsPage />
      </MemoryRouter>,
    );
    const title = await waitFor(() => screen.getByText('a/b?c#d'));
    fireEvent.click(title);
    expect(navigate).toHaveBeenCalledWith('/agents/a%2Fb%3Fc%23d');
  });
});
