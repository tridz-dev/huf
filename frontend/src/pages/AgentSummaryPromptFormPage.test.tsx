// @vitest-environment jsdom
import '@testing-library/jest-dom/vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({
  getAgentSummaryPrompt: vi.fn(),
  getAgentSummaryPromptUsageCount: vi.fn(() => Promise.resolve(0)),
  getAgentsUsingSummaryPrompt: vi.fn(() => Promise.resolve([])),
}));

vi.mock('@/hooks/permissions/useResourceAccess', () => ({
  useResourceAccess: () => ({ canDelete: true }),
}));
vi.mock('@/services/agentSummaryPromptApi', () => ({
  getAgentSummaryPrompt: api.getAgentSummaryPrompt,
  getAgentSummaryPromptUsageCount: api.getAgentSummaryPromptUsageCount,
  getAgentsUsingSummaryPrompt: api.getAgentsUsingSummaryPrompt,
  createAgentSummaryPrompt: vi.fn(),
  createAgentSummaryPromptNewVersion: vi.fn(),
  deleteAgentSummaryPrompt: vi.fn(),
  forkAgentSummaryPrompt: vi.fn(),
  updateAgentSummaryPrompt: vi.fn(),
}));
vi.mock('@/components/agent/AgentPromptNewVersionDialog', () => ({ AgentPromptNewVersionDialog: () => null }));
vi.mock('@/components/agent/InstructionsTextarea', () => ({
  InstructionsTextarea: ({ value, onChange }: { value: string; onChange: (value: string) => void }) => (
    <textarea aria-label="Prompt body" value={value} onChange={(event) => onChange(event.target.value)} />
  ),
}));
vi.mock('@/hooks/useSaveShortcut', () => ({ useSaveShortcut: vi.fn() }));
vi.mock('@/components/common/InlineEditName', () => ({ InlineEditName: () => null }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import { AgentSummaryPromptFormPage } from './AgentSummaryPromptFormPage';

const doc = (over: Record<string, unknown> = {}) => ({
  name: 'SP1',
  title: 'Summarizer',
  slug: 'summarizer',
  prompt_body: 'Summarize the conversation',
  is_active: 1,
  visibility: 'Private',
  version: 1,
  is_latest: 1,
  ...over,
});

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/summary-prompts/:id" element={<AgentSummaryPromptFormPage />} />
      </Routes>
    </MemoryRouter>
  );
}

describe('AgentSummaryPromptFormPage version actions', () => {
  beforeEach(() => {
    vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} });
    api.getAgentSummaryPrompt.mockReset();
    api.getAgentSummaryPromptUsageCount.mockReset();
    api.getAgentsUsingSummaryPrompt.mockReset();
    api.getAgentSummaryPromptUsageCount.mockResolvedValue(0);
    api.getAgentsUsingSummaryPrompt.mockResolvedValue([]);
    api.getAgentSummaryPrompt.mockResolvedValue(doc());
  });
  afterEach(cleanup);

  it('hides Create new version for an older record while preserving Fork', async () => {
    api.getAgentSummaryPrompt.mockResolvedValue(doc({ is_latest: 0 }));
    const { container } = renderAt('/summary-prompts/SP1');
    expect(await screen.findByText('Historical')).toBeInTheDocument();

    const menuTrigger = container.querySelector('button[aria-haspopup="menu"]:has(svg.lucide-ellipsis-vertical)');
    expect(menuTrigger).toBeInTheDocument();
    fireEvent.keyDown(menuTrigger!, { key: 'Enter' });

    expect(screen.queryByText('Create new version')).not.toBeInTheDocument();
    expect(screen.getByText('Fork prompt')).toBeInTheDocument();
  });

  it('keeps Create new version available for the latest record', async () => {
    const { container } = renderAt('/summary-prompts/SP1');
    expect(await screen.findByText('Latest')).toBeInTheDocument();

    const menuTrigger = container.querySelector('button[aria-haspopup="menu"]:has(svg.lucide-ellipsis-vertical)');
    expect(menuTrigger).toBeInTheDocument();
    fireEvent.keyDown(menuTrigger!, { key: 'Enter' });

    expect(screen.getByText('Create new version')).toBeInTheDocument();
  });
});
