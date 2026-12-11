// @vitest-environment jsdom
import '@testing-library/jest-dom/vitest';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useForm } from 'react-hook-form';
import type { SkillDoc } from '@/types/skill.types';

const api = vi.hoisted(() => ({ getSkill: vi.fn(), previewSkillMd: vi.fn() }));
vi.mock('@/services/skillApi', () => api);

import { Form } from '@/components/ui/form';
import { SkillPublishSection } from './SkillPublishSection';
import { mapDocToFormValues } from './skillFormSchema';

const BASE: Partial<SkillDoc> = {
  name: 'demo',
  skill_name: 'demo',
  title: 'Demo',
  source_type: 'Local',
  status: 'Active',
  publish_over_mcp: 0,
  published_clients: [],
};

function Harness({ doc }: { doc: Partial<SkillDoc> }) {
  const form = useForm({ defaultValues: mapDocToFormValues(doc) });
  return (
    <Form {...form}>
      <SkillPublishSection form={form} />
    </Form>
  );
}

function setup(doc: Partial<SkillDoc>, saved: Partial<SkillDoc> = doc) {
  api.getSkill.mockResolvedValue({ ...BASE, ...saved });
  render(<Harness doc={{ ...BASE, ...doc }} />);
}

const toggle = () => screen.getByRole('switch', { name: 'Publish over MCP' });

describe('SkillPublishSection toggle', () => {
  beforeEach(() => vi.resetAllMocks());

  it('can be turned on for an Active local skill', async () => {
    setup({});
    await waitFor(() => expect(api.getSkill).toHaveBeenCalled());
    expect(toggle()).toBeEnabled();
    await userEvent.click(toggle());
    expect(toggle()).toBeChecked();
  });

  it.each([
    ['an MCP-origin skill', { source_type: 'MCP' as const }, {}, /imported from an MCP server cannot be published/],
    ['a non-Active skill', { status: 'Draft' as const }, {}, /Only Active skills can be published/],
    ['a skill with incomplete files', {}, { files_incomplete: 1 as const }, /could not be stored/],
    [
      'a converted skill not yet confirmed',
      {},
      { converted_from_mcp: 1 as const, confirm_publish_converted: 0 as const },
      /System Manager must confirm/,
    ],
  ])('is disabled with a reason for %s', async (_label, form, saved, reason) => {
    setup(form, saved);
    await waitFor(() => expect(api.getSkill).toHaveBeenCalled());
    await screen.findByText(reason);
    expect(toggle()).toBeDisabled();
  });

  it('stays enabled for a converted skill once confirmed', async () => {
    setup({}, { converted_from_mcp: 1, confirm_publish_converted: 1 });
    await waitFor(() => expect(api.getSkill).toHaveBeenCalled());
    expect(screen.queryByText(/System Manager must confirm/)).not.toBeInTheDocument();
    expect(toggle()).toBeEnabled();
  });

  it('still lets an already published skill be switched off while a reason applies', async () => {
    setup({ status: 'Draft', publish_over_mcp: 1 });
    await screen.findByText(/Only Active skills can be published/);
    expect(toggle()).toBeEnabled();
  });
});

describe('SkillPublishSection allowlist', () => {
  beforeEach(() => vi.resetAllMocks());

  it('explains that an empty list means nobody can see the skill', async () => {
    setup({ publish_over_mcp: 1 });
    expect(await screen.findByText(/not visible to anyone/)).toBeInTheDocument();
  });

  it('adds a client, rejects a duplicate and removes it again', async () => {
    setup({ publish_over_mcp: 1 });
    await userEvent.type(screen.getByLabelText('Client'), ' key-1 ');
    await userEvent.click(screen.getByRole('button', { name: /Add client/ }));
    expect(screen.getByText('key-1')).toBeInTheDocument();
    expect(screen.queryByText(/not visible to anyone/)).not.toBeInTheDocument();

    await userEvent.type(screen.getByLabelText('Client'), 'key-1');
    expect(screen.getByText(/already on the list/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Add client/ })).toBeDisabled();

    await userEvent.click(screen.getByRole('button', { name: 'Remove key-1' }));
    expect(screen.queryByText('key-1')).not.toBeInTheDocument();
    expect(screen.getByText(/not visible to anyone/)).toBeInTheDocument();
  });

  it('offers only the client types that can match a caller', async () => {
    setup({ publish_over_mcp: 1 });
    const options = Array.from((screen.getByLabelText('Client type') as HTMLSelectElement).options).map(
      (o) => o.value
    );
    expect(options).toEqual(['Huf API Key', 'OAuth Client']);
  });

  it('keeps the client type with the entry', async () => {
    setup({ publish_over_mcp: 1 });
    await userEvent.selectOptions(screen.getByLabelText('Client type'), 'OAuth Client');
    await userEvent.type(screen.getByLabelText('Client'), 'abc');
    await userEvent.click(screen.getByRole('button', { name: /Add client/ }));
    expect(screen.getByText('OAuth Client:')).toBeInTheDocument();
  });
});

describe('SkillPublishSection preview', () => {
  beforeEach(() => vi.resetAllMocks());

  it('renders SKILL.md as text, so HTML-looking content is shown escaped', async () => {
    const html = '---\nname: demo\n---\n<img src=x onerror="alert(1)"><script>alert(2)</script>';
    api.previewSkillMd.mockResolvedValue({ name: 'demo', skill_md: html, frontmatter: {}, blockers: ['A description is required.'] });
    setup({});
    await userEvent.click(screen.getByRole('button', { name: 'Preview SKILL.md' }));
    const pre = await screen.findByText(/onerror/);
    expect(pre.tagName).toBe('PRE');
    expect(pre.textContent).toBe(html);
    expect(pre.querySelector('img, script')).toBeNull();
    expect(screen.getByText('A description is required.')).toBeInTheDocument();
    expect(api.previewSkillMd).toHaveBeenCalledWith('demo');
  });

  it('shows blockers as plain text, so < and & appear literally', async () => {
    const blockers = [
      'Metadata key io.modelcontextprotocol/<img src=x onerror=1> & more is reserved.',
      'Another published skill already uses the name foo-bar & baz.',
    ];
    api.previewSkillMd.mockResolvedValue({ name: 'demo', skill_md: 'x', frontmatter: {}, blockers });
    setup({});
    await userEvent.click(screen.getByRole('button', { name: 'Preview SKILL.md' }));
    for (const blocker of blockers) {
      const item = await screen.findByText(blocker);
      expect(item.tagName).toBe('LI');
      expect(item.textContent).toBe(blocker);
    }
    const items = screen.getAllByRole('listitem');
    expect(items.some((li) => li.querySelector('img, strong'))).toBe(false);
    expect(screen.queryByText(/&lt;|&amp;/)).not.toBeInTheDocument();
  });

  it('shows the error when the preview fails', async () => {
    api.previewSkillMd.mockRejectedValue(new Error('boom'));
    setup({});
    await userEvent.click(screen.getByRole('button', { name: 'Preview SKILL.md' }));
    expect(await screen.findByRole('alert')).toBeInTheDocument();
  });

  it('asks to save a new skill before previewing', () => {
    api.getSkill.mockResolvedValue(BASE);
    render(<Harness doc={{ ...BASE, skill_name: '' }} />);
    expect(screen.getByText(/Save the skill to preview/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Preview SKILL.md' })).not.toBeInTheDocument();
  });
});

describe('SkillPublishSection read-only badge', () => {
  beforeEach(() => vi.resetAllMocks());

  const FILE_BACKED = {
    source_type: 'App Provided' as const,
    source_path: 'skills/huf-app-builder',
    provider_app: 'huf',
    publish_over_mcp: 1 as const,
    published_clients: [{ client_type: 'Huf API Key' as const, client_ref: 'key-9' }],
  };

  it('marks a file-backed skill but keeps the publish switch and the client list editable', async () => {
    setup(FILE_BACKED);
    expect(await screen.findByText('From app folder (read-only)')).toBeInTheDocument();
    expect(toggle()).toBeEnabled();
    expect(screen.getByLabelText('Client')).toBeEnabled();
    expect(screen.getByLabelText('Client type')).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Remove key-9' })).toBeEnabled();
    await userEvent.click(toggle());
    expect(toggle()).not.toBeChecked();
    await userEvent.click(toggle());
    await userEvent.type(screen.getByLabelText('Client'), 'key-10');
    await userEvent.click(screen.getByRole('button', { name: /Add client/ }));
    expect(screen.getByText('key-10')).toBeInTheDocument();
  });

  it('can publish an unpublished file-backed skill', async () => {
    setup({ ...FILE_BACKED, publish_over_mcp: 0, published_clients: [] });
    await screen.findByText('From app folder (read-only)');
    expect(toggle()).toBeEnabled();
    await userEvent.click(toggle());
    expect(toggle()).toBeChecked();
  });

  it('does not mark an App Provided skill whose source path is not a skills folder', async () => {
    setup({ ...FILE_BACKED, source_path: 'hooks/skills' });
    await waitFor(() => expect(api.getSkill).toHaveBeenCalled());
    expect(screen.queryByText('From app folder (read-only)')).not.toBeInTheDocument();
    expect(toggle()).toBeEnabled();
  });
});
