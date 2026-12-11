// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';

vi.mock('@/components/external/ExternalCapabilitiesTab', () => ({ ExternalCapabilitiesTab: () => <div>published-view</div> }));
vi.mock('@/hooks/permissions/useResourceAccess', () => ({ useResourceAccess: () => ({ canCreate: false }) }));
vi.mock('@/services/mcpApi', () => ({ getMCPServers: vi.fn().mockResolvedValue({ items: [], hasMore: false, total: 0 }) }));
vi.mock('@/layouts/PageFrame', () => ({
  PageFrame: ({ tabs, children }: { tabs?: React.ReactNode; children: React.ReactNode }) => <div>{tabs}{children}</div>,
}));

import McpListingPage from './McpListingPage';

const at = (url: string) => render(<MemoryRouter initialEntries={[url]}><McpListingPage /></MemoryRouter>);

describe('McpListingPage tabs', () => {
  it('shows the published capabilities view for ?tab=published', () => {
    at('/mcp?tab=published');
    expect(screen.getByText('published-view')).toBeInTheDocument();
  });

  it('switches from the servers list to the published view', async () => {
    at('/mcp');
    expect(screen.queryByText('published-view')).toBeNull();
    await userEvent.click(screen.getByRole('tab', { name: 'Published to clients' }));
    expect(await screen.findByText('published-view')).toBeInTheDocument();
  });
});
