// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { ChatWindowHeader } from './ChatWindowHeader';

afterEach(cleanup);

vi.mock('@/lib/frappe-sdk', () => ({
  call: { post: vi.fn(), get: vi.fn() },
  db: { getDoc: vi.fn().mockResolvedValue({}), getDocList: vi.fn().mockResolvedValue([]) },
  auth: { getLoggedInUser: vi.fn() },
  frappe: {},
}));
vi.mock('@/services/chatApi', () => ({
  getConversation: vi.fn().mockResolvedValue({ agent: 'agent-a', model: 'gpt-5.4-mini', title: 'Refund policy', status: 'Active' }),
  hostFromConversation: vi.fn(() => null),
}));
vi.mock('@/services/agentApi', () => ({
  getAgent: vi.fn().mockResolvedValue({ name: 'agent-a', agent_name: 'Agent A', model: 'gpt-4o' }),
  getChatAgents: vi.fn().mockResolvedValue([]),
}));
vi.mock('@/services/projectApi', () => ({ getProject: vi.fn().mockResolvedValue(null) }));
vi.mock('./header/AgentSwitcher', () => ({
  AgentSwitcher: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

function renderHeader(extra: Partial<React.ComponentProps<typeof ChatWindowHeader>> = {}) {
  return render(
    <MemoryRouter>
      <ChatWindowHeader chatId="CONV-1" {...extra} />
    </MemoryRouter>,
  );
}

describe('ChatWindowHeader density', () => {
  it('does not print the model name on the header line', async () => {
    renderHeader();
    await screen.findByRole('button', { name: /Refund policy/ });
    expect(screen.queryByText('gpt-5.4-mini')).not.toBeInTheDocument();
    expect(screen.queryByText(/^GPT/i)).not.toBeInTheDocument();
  });

  it('keeps the model discoverable: tooltip on the agent name and the overflow menu', async () => {
    const user = userEvent.setup();
    renderHeader();
    const nameButton = await screen.findByRole('button', { name: /Refund policy/ });
    expect(nameButton.getAttribute('title')).toMatch(/Agent A · .+/);
    await user.click(screen.getByRole('button', { name: /more|menu|actions/i }));
    expect(await screen.findByTestId('header-model-label')).toHaveTextContent(/Model: /);
  });

  it('renders the analytics toggle only when a handler is supplied', async () => {
    const { unmount } = renderHeader();
    await screen.findByRole('button', { name: /Refund policy/ });
    expect(screen.queryByText('Show analytics')).not.toBeInTheDocument();
    unmount();
    renderHeader({ onToggleAnalyticsPane: () => {} });
    await screen.findByRole('button', { name: /Refund policy/ });
    expect(screen.getByRole('button', { name: 'Show analytics' })).toBeInTheDocument();
  });
});
