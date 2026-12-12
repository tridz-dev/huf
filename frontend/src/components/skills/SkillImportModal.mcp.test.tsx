// @vitest-environment jsdom
import '@testing-library/jest-dom/vitest';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { McpSkillDiscovery } from '@/types/skill.types';

const api = vi.hoisted(() => ({
  getSkillDestinations: vi.fn(),
  getEnabledMcpServers: vi.fn(),
  discoverMcpSkills: vi.fn(),
  importMcpSkill: vi.fn(),
  importSkillFromGit: vi.fn(),
  importSkillFromCommonDestination: vi.fn(),
  importSkillFromHuf: vi.fn(),
  getSkill: vi.fn(),
  refreshMcpSkill: vi.fn(),
}));
vi.mock('@/services/skillApi', () => api);
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

vi.mock('@/components/category/CategoryTab', () => ({ CategoryTab: () => null }));

import { useForm } from 'react-hook-form';
import { Form } from '@/components/ui/form';
import { SkillImportModal } from './SkillImportModal';
import { SkillGeneralTab } from './SkillGeneralTab';
import { mapDocToFormValues } from './skillFormSchema';
import type { SkillDoc } from '@/types/skill.types';

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??= ResizeObserverStub as unknown as typeof ResizeObserver;
Element.prototype.scrollIntoView ??= () => {};
Element.prototype.hasPointerCapture ??= () => false;
Element.prototype.releasePointerCapture ??= () => {};

const DISCOVERY: McpSkillDiscovery = {
  server: 'figma',
  already_imported: { 'skill://old/SKILL.md': 'old-skill' },
  skills: [
    {
      uri: 'skill://figma-use/SKILL.md',
      name: 'figma-use',
      description: 'Drive Figma files',
      discovery_mode: 'sep2640',
      file_count: 3,
      declared_bytes: 2048,
      supported: true,
    },
    {
      uri: 'skill://old/SKILL.md',
      name: 'old-skill',
      discovery_mode: 'index',
      file_count: 1,
      declared_bytes: 100,
      supported: true,
    },
    {
      uri: 'skill://huge/SKILL.md',
      name: 'huge',
      discovery_mode: 'resources',
      file_count: 900,
      declared_bytes: null,
      supported: false,
      unsupported_reason: 'more than 512 files',
    },
  ],
};

async function openMcpTabAndDiscover() {
  const user = userEvent.setup();
  render(<SkillImportModal open onOpenChange={() => {}} onSuccess={vi.fn()} />);
  await user.click(screen.getByRole('tab', { name: /MCP server/ }));
  await user.click(await screen.findByRole('combobox', { name: /MCP server/ }));
  await user.click(await screen.findByRole('option', { name: 'Figma' }));
  await user.click(screen.getByRole('button', { name: 'Discover' }));
  await screen.findByText('figma-use');
  return user;
}

describe('SkillImportModal MCP server tab', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.getSkillDestinations.mockResolvedValue([]);
    api.getEnabledMcpServers.mockResolvedValue([{ name: 'figma', server_name: 'Figma' }]);
    api.discoverMcpSkills.mockResolvedValue(DISCOVERY);
  });

  it('lists discovered skills and shows why an entry is unsupported', async () => {
    await openMcpTabAndDiscover();
    expect(api.discoverMcpSkills).toHaveBeenCalledWith('figma');

    const row = screen.getByText('figma-use').closest('tr') as HTMLElement;
    expect(within(row).getByText('Drive Figma files')).toBeInTheDocument();
    expect(within(row).getByText('3')).toBeInTheDocument();
    expect(within(row).getByText('2 KB')).toBeInTheDocument();
    expect(within(row).getByText('Skills list')).toBeInTheDocument();

    expect(screen.getByText(/Not supported: more than 512 files/)).toBeInTheDocument();
    expect(screen.getByRole('checkbox', { name: 'Select huge' })).toBeDisabled();
    expect(screen.getByText('Already imported as old-skill')).toBeInTheDocument();
    expect(screen.getByRole('checkbox', { name: 'Select old-skill' })).toBeDisabled();
  });

  it('imports the selected skills and reports each as a draft', async () => {
    api.importMcpSkill.mockResolvedValue({
      skill: 'figma-use',
      status: 'Draft',
      files_stored: ['SKILL.md'],
      files_skipped: [{ file_path: 'scripts/run.sh', reason: 'not a text file' }],
      warnings: [],
    });
    const user = await openMcpTabAndDiscover();

    const importButton = screen.getByRole('button', { name: 'Import selected' });
    expect(importButton).toBeDisabled();
    await user.click(screen.getByRole('checkbox', { name: 'Select figma-use' }));
    await user.click(screen.getByRole('button', { name: 'Import selected (1)' }));

    await waitFor(() =>
      expect(api.importMcpSkill).toHaveBeenCalledWith('figma', 'skill://figma-use/SKILL.md', 1)
    );
    expect(await screen.findByText(/Draft: review then activate/)).toBeInTheDocument();
    expect(screen.getByText(/Not stored: scripts\/run\.sh/)).toBeInTheDocument();
    expect(screen.getByRole('checkbox', { name: 'Select figma-use' })).toBeDisabled();
  });

  it('keeps a failed skill selected and shows its error', async () => {
    api.importMcpSkill.mockRejectedValue(new Error('digest mismatch'));
    const user = await openMcpTabAndDiscover();
    await user.click(screen.getByRole('checkbox', { name: 'Select figma-use' }));
    await user.click(screen.getByRole('button', { name: 'Import selected (1)' }));
    expect(await screen.findByText('digest mismatch')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Import selected (1)' })).toBeEnabled();
  });

  it('shows the error when discovery fails', async () => {
    api.discoverMcpSkills.mockRejectedValue(new Error('Server unreachable'));
    const user = userEvent.setup();
    render(<SkillImportModal open onOpenChange={() => {}} />);
    await user.click(screen.getByRole('tab', { name: /MCP server/ }));
    await user.click(await screen.findByRole('combobox', { name: /MCP server/ }));
    await user.click(await screen.findByRole('option', { name: 'Figma' }));
    await user.click(screen.getByRole('button', { name: 'Discover' }));
    expect(await screen.findByText('Server unreachable')).toBeInTheDocument();
  });
});

const MCP_SKILL = {
  name: 'figma-use',
  skill_name: 'figma-use',
  title: 'Figma use',
  description: 'Drive Figma files',
  instructions: 'old text',
  source_type: 'MCP',
  source_mcp_server: 'figma',
  source_url: 'skill://figma-use/SKILL.md',
  discovery_mode: 'sep2640',
  status: 'Active',
  skill_files: [{ file_path: 'references/api.md', size: 1536 }],
} as unknown as SkillDoc;

const DIFF = {
  skill: 'figma-use',
  changed: true,
  applied: false,
  diff: {
    added: ['references/new.md'],
    removed: [],
    changed: [],
    instructions_changed: true,
    description_changed: false,
    diffs: { 'SKILL.md': '-old text\n+new text' },
  },
};

function Harness() {
  const form = useForm({ defaultValues: mapDocToFormValues(MCP_SKILL) });
  return (
    <Form {...form}>
      <SkillGeneralTab
        form={form as never}
        selectedCategory={null}
        onAddCategory={() => {}}
        onRemoveCategory={() => {}}
        onEditCategory={() => {}}
      />
    </Form>
  );
}

describe('Skill page MCP source section', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.getSkill.mockResolvedValue(MCP_SKILL);
  });

  it('shows the origin and a read-only list of supporting files', async () => {
    render(<Harness />);
    expect(await screen.findByText('Source: MCP server figma')).toBeInTheDocument();
    expect(screen.getByText('references/api.md')).toBeInTheDocument();
    expect(screen.getByText('2 KB')).toBeInTheDocument();
    expect(screen.queryByRole('textbox', { name: /references\/api\.md/ })).toBeNull();
  });

  it('checks for updates, shows the diff, then applies', async () => {
    api.refreshMcpSkill.mockResolvedValueOnce({ ...DIFF, local_edits: false });
    api.refreshMcpSkill.mockResolvedValueOnce({ ...DIFF, local_edits: false, applied: true, reset_to_draft: true });
    const user = userEvent.setup();
    render(<Harness />);
    await user.click(await screen.findByRole('button', { name: /Check for updates/ }));
    expect(await screen.findByText('Added: references/new.md')).toBeInTheDocument();
    expect(api.refreshMcpSkill).toHaveBeenCalledWith('figma-use');
    expect(screen.queryByRole('button', { name: /Overwrite/ })).toBeNull();

    await user.click(screen.getByRole('button', { name: 'Apply' }));
    await waitFor(() => expect(api.refreshMcpSkill).toHaveBeenLastCalledWith('figma-use', 1, 0));
  });

  it('warns about local edits and only forces after a confirm', async () => {
    api.refreshMcpSkill.mockResolvedValueOnce({ ...DIFF, local_edits: true });
    api.refreshMcpSkill.mockResolvedValueOnce({ ...DIFF, local_edits: true, applied: true });
    const user = userEvent.setup();
    render(<Harness />);
    await user.click(await screen.findByRole('button', { name: /Check for updates/ }));
    expect(await screen.findByText(/edited here after it was imported/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Apply' })).toBeNull();

    await user.click(screen.getByRole('button', { name: 'Overwrite local edits and apply' }));
    expect(api.refreshMcpSkill).toHaveBeenCalledTimes(1);
    await user.click(await screen.findByRole('button', { name: 'Overwrite and apply' }));
    await waitFor(() => expect(api.refreshMcpSkill).toHaveBeenLastCalledWith('figma-use', 1, 1));
  });

  it('says so when the skill is up to date', async () => {
    api.refreshMcpSkill.mockResolvedValue({ skill: 'figma-use', changed: false, applied: false, local_edits: false });
    const user = userEvent.setup();
    render(<Harness />);
    await user.click(await screen.findByRole('button', { name: /Check for updates/ }));
    await waitFor(() => expect(api.refreshMcpSkill).toHaveBeenCalled());
    expect(screen.queryByRole('button', { name: 'Apply' })).toBeNull();
  });
});
