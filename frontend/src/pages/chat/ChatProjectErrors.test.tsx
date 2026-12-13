// @vitest-environment jsdom
import { act, fireEvent, render, screen } from '@testing-library/react';
import type { ReactNode } from 'react';
import { Link, MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { createProject, getProject, listProjects } from '@/services/projectApi';
import ChatProjectPage from './ChatProjectPage';
import { ChatProjectsPage } from './ChatProjectsPage';

vi.mock('@/services/projectApi', () => ({
  createProject: vi.fn(),
  getProject: vi.fn(),
  listProjects: vi.fn(),
}));
vi.mock('@/components/chat/rail/ChatShellFrame', () => ({
  ChatShellFrame: ({ children }: { children: ReactNode }) => children,
}));
vi.mock('@/components/chat/useChatList', () => ({
  useChatList: () => ({ chats: [], error: true }),
}));

const project = { name: 'launch', project_name: 'Launch plan', status: 'Open' };

function renderProjects(path = '/chat/projects') {
  render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/chat/projects" element={<ChatProjectsPage />} />
        <Route
          path="/chat/projects/:projectId"
          element={<><Link to="/chat/projects/launch">Switch project</Link><ChatProjectPage /></>}
        />
      </Routes>
    </MemoryRouter>
  );
}

beforeEach(() => vi.resetAllMocks());

describe('Chat project failures', () => {
  it('renders retry after a rejected detail load and recovers independently of chat errors', async () => {
    vi.mocked(getProject).mockRejectedValueOnce(new Error('Unavailable')).mockResolvedValueOnce(project);
    renderProjects('/chat/projects/launch');

    expect(await screen.findByText('Could not load this project')).toBeInTheDocument();
    expect(screen.queryByText('Could not load conversations')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByText('Launch plan')).toBeInTheDocument();
    expect(screen.queryByText('Could not load this project')).not.toBeInTheDocument();
    // The conversation list failure is its own, independent state.
    expect(screen.getByText('Could not load conversations')).toBeInTheDocument();
  });

  it('ignores a late rejection after navigating to another project', async () => {
    let rejectFirst!: (reason: Error) => void;
    vi.mocked(getProject).mockImplementationOnce(() => new Promise((_, reject) => {
      rejectFirst = reject;
    })).mockResolvedValueOnce(project);
    renderProjects('/chat/projects/previous');

    fireEvent.click(screen.getByRole('link', { name: 'Switch project' }));
    expect(await screen.findByText('Launch plan')).toBeInTheDocument();
    await act(async () => rejectFirst(new Error('Previous request failed')));
    expect(screen.queryByText('Could not load this project')).not.toBeInTheDocument();
    expect(screen.getByText('Launch plan')).toBeInTheDocument();
  });

  it('shows a retryable list error and recovers', async () => {
    vi.mocked(listProjects).mockRejectedValueOnce(new Error('Unavailable')).mockResolvedValueOnce([project]);
    renderProjects();

    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load projects');
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByText('Launch plan')).toBeInTheDocument();
  });

  it('preserves the draft on create failure and opens the new project without another list request', async () => {
    vi.mocked(listProjects).mockResolvedValueOnce([{ ...project, name: 'existing', project_name: 'Existing project' }]);
    vi.mocked(createProject).mockRejectedValueOnce(new Error('Create unavailable')).mockResolvedValueOnce(project);
    vi.mocked(getProject).mockResolvedValueOnce(project);
    renderProjects();

    expect(await screen.findByText('Existing project')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Project' }));
    const name = screen.getByRole('textbox', { name: 'Name' });
    fireEvent.change(name, { target: { value: 'Launch plan' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create project' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not create project.');
    expect(name).toHaveValue('Launch plan');
    const retry = screen.getByRole('button', { name: 'Create project' });
    expect(retry).toBeEnabled();
    fireEvent.click(retry);

    expect(await screen.findByText('Launch plan')).toBeInTheDocument();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(createProject).toHaveBeenCalledTimes(2);
    expect(listProjects).toHaveBeenCalledTimes(1);
    expect(getProject).toHaveBeenCalledWith('launch');
  });
});
