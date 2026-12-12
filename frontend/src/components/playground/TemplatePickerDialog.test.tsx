// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const toast = vi.hoisted(() => ({ error: vi.fn(), info: vi.fn(), success: vi.fn() }));
vi.mock('sonner', () => ({ toast }));
vi.mock('@/services/agentPromptApi', () => ({ getAgentPrompts: vi.fn() }));
// jsdom has no ResizeObserver (Radix ScrollArea needs it)
vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} });

import { getAgentPrompts } from '@/services/agentPromptApi';
import { TemplatePickerDialog } from './TemplatePickerDialog';

const docs = [
  { name: 'AP-1', title: 'Greeter', description: 'Says hello', tags: 'chat,support', visibility: 'Public', prompt_body: 'Hello {{x}}', is_active: 1 },
  { name: 'AP-2', title: 'Summarizer', description: 'Condenses text', tags: 'docs', prompt_body: 'Summarize', is_active: 1 },
];

function mount(open = true) {
  const onOpenChange = vi.fn();
  const onLoadTemplate = vi.fn();
  const utils = render(<TemplatePickerDialog open={open} onOpenChange={onOpenChange} onLoadTemplate={onLoadTemplate} />);
  return { onOpenChange, onLoadTemplate, ...utils };
}

beforeEach(() => {
  vi.mocked(getAgentPrompts).mockReset();
  Object.values(toast).forEach((fn) => fn.mockReset());
});

describe('TemplatePickerDialog', () => {
  it('does not fetch while closed', () => {
    mount(false);
    expect(getAgentPrompts).not.toHaveBeenCalled();
  });

  it('loads active templates on open (array response) and renders badges', async () => {
    vi.mocked(getAgentPrompts).mockResolvedValue(docs as never);
    mount();
    expect(await screen.findByText('Greeter')).toBeVisible();
    expect(getAgentPrompts).toHaveBeenCalledWith({ status: 'active', limit: 100 });
    expect(screen.getByText('Public')).toBeVisible();
    // visibility defaults to Private
    expect(screen.getByText('Private')).toBeVisible();
    expect(screen.getByText('Says hello')).toBeVisible();
    expect(screen.getByText('chat,support')).toBeVisible();
  });

  it('accepts the paginated { items } response shape', async () => {
    vi.mocked(getAgentPrompts).mockResolvedValue({ items: docs, hasMore: false } as never);
    mount();
    expect(await screen.findByText('Summarizer')).toBeVisible();
  });

  it('shows a spinner while loading, then no empty message', async () => {
    let resolve!: (v: unknown) => void;
    vi.mocked(getAgentPrompts).mockReturnValue(new Promise((r) => { resolve = r; }) as never);
    mount();
    expect(screen.queryByText('No active templates found.')).toBeNull();
    resolve(docs);
    expect(await screen.findByText('Greeter')).toBeVisible();
  });

  it('filters by title, description and tags, case-insensitively', async () => {
    vi.mocked(getAgentPrompts).mockResolvedValue(docs as never);
    mount();
    await screen.findByText('Greeter');
    const search = screen.getByPlaceholderText('Search templates...');
    fireEvent.change(search, { target: { value: 'SUMMAR' } });
    expect(screen.queryByText('Greeter')).toBeNull();
    expect(screen.getByText('Summarizer')).toBeVisible();
    fireEvent.change(search, { target: { value: 'hello' } });
    expect(screen.getByText('Greeter')).toBeVisible();
    expect(screen.queryByText('Summarizer')).toBeNull();
    fireEvent.change(search, { target: { value: 'support' } });
    expect(screen.getByText('Greeter')).toBeVisible();
  });

  it('shows the no-match message when the search excludes everything', async () => {
    vi.mocked(getAgentPrompts).mockResolvedValue(docs as never);
    mount();
    await screen.findByText('Greeter');
    fireEvent.change(screen.getByPlaceholderText('Search templates...'), { target: { value: 'zzz' } });
    expect(screen.getByText('No templates match your search.')).toBeVisible();
  });

  it('tolerates templates with no description or tags while searching', async () => {
    vi.mocked(getAgentPrompts).mockResolvedValue([{ name: 'AP-3', title: 'Bare', prompt_body: 'b', is_active: 1 }] as never);
    mount();
    await screen.findByText('Bare');
    fireEvent.change(screen.getByPlaceholderText('Search templates...'), { target: { value: 'nope' } });
    expect(screen.getByText('No templates match your search.')).toBeVisible();
  });

  it('shows the empty message when there are no active templates', async () => {
    vi.mocked(getAgentPrompts).mockResolvedValue([] as never);
    mount();
    expect(await screen.findByText('No active templates found.')).toBeVisible();
  });

  it('selecting a template passes the whole doc, closes the dialog and toasts', async () => {
    vi.mocked(getAgentPrompts).mockResolvedValue(docs as never);
    const { onLoadTemplate, onOpenChange } = mount();
    fireEvent.click(await screen.findByText('Summarizer'));
    expect(onLoadTemplate).toHaveBeenCalledWith(docs[1]);
    expect(onOpenChange).toHaveBeenCalledWith(false);
    expect(toast.success).toHaveBeenCalledWith('Loaded template: Summarizer');
  });

  it('toasts an error and shows the empty state when loading fails', async () => {
    vi.mocked(getAgentPrompts).mockRejectedValue(new Error('network down'));
    mount();
    await waitFor(() => expect(toast.error).toHaveBeenCalledTimes(1));
    expect(toast.error.mock.calls[0][0]).toMatch(/^Failed to load templates: /);
    expect(await screen.findByText('No active templates found.')).toBeVisible();
  });

  it('refetches and resets the search each time it is reopened', async () => {
    vi.mocked(getAgentPrompts).mockResolvedValue(docs as never);
    const onOpenChange = vi.fn();
    const onLoadTemplate = vi.fn();
    const { rerender } = render(<TemplatePickerDialog open onOpenChange={onOpenChange} onLoadTemplate={onLoadTemplate} />);
    await screen.findByText('Greeter');
    fireEvent.change(screen.getByPlaceholderText('Search templates...'), { target: { value: 'zzz' } });
    rerender(<TemplatePickerDialog open={false} onOpenChange={onOpenChange} onLoadTemplate={onLoadTemplate} />);
    rerender(<TemplatePickerDialog open onOpenChange={onOpenChange} onLoadTemplate={onLoadTemplate} />);
    await waitFor(() => expect(getAgentPrompts).toHaveBeenCalledTimes(2));
    expect((await screen.findByPlaceholderText('Search templates...') as HTMLInputElement).value).toBe('');
    expect(await screen.findByText('Greeter')).toBeVisible();
  });

  it('ignores a response that arrives after the dialog closed', async () => {
    let resolve!: (v: unknown) => void;
    vi.mocked(getAgentPrompts).mockReturnValue(new Promise((r) => { resolve = r; }) as never);
    const onOpenChange = vi.fn();
    const onLoadTemplate = vi.fn();
    const { rerender } = render(<TemplatePickerDialog open onOpenChange={onOpenChange} onLoadTemplate={onLoadTemplate} />);
    rerender(<TemplatePickerDialog open={false} onOpenChange={onOpenChange} onLoadTemplate={onLoadTemplate} />);
    resolve(docs);
    await Promise.resolve();
    expect(toast.error).not.toHaveBeenCalled();
  });
});
