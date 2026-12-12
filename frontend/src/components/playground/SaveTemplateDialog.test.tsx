// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const toast = vi.hoisted(() => ({ error: vi.fn(), info: vi.fn(), success: vi.fn() }));
vi.mock('sonner', () => ({ toast }));
vi.mock('@/services/consoleApi', () => ({ savePromptTemplate: vi.fn() }));
vi.mock('@/services/agentPromptApi', () => ({
  updateAgentPrompt: vi.fn(),
  createAgentPromptNewVersion: vi.fn(),
  forkAgentPrompt: vi.fn(),
}));
vi.mock('@/services/categoryApi', () => ({ getCategories: vi.fn() }));

import { createAgentPromptNewVersion, forkAgentPrompt, updateAgentPrompt } from '@/services/agentPromptApi';
import { getCategories } from '@/services/categoryApi';
import { savePromptTemplate } from '@/services/consoleApi';
import { SaveTemplateDialog } from './SaveTemplateDialog';

const loaded = { name: 'AP-1', title: 'Greeting', version: 2 };

function mount(props: Partial<React.ComponentProps<typeof SaveTemplateDialog>> = {}) {
  const onOpenChange = vi.fn();
  const onSaved = vi.fn();
  render(<SaveTemplateDialog open onOpenChange={onOpenChange} promptBody="BODY" onSaved={onSaved} {...props} />);
  return { onOpenChange, onSaved };
}

const click = (name: string | RegExp) => fireEvent.click(screen.getByRole('button', { name }));

beforeEach(() => {
  vi.resetAllMocks();
  Element.prototype.scrollIntoView = vi.fn();
  vi.mocked(getCategories).mockResolvedValue([]);
});

describe('SaveTemplateDialog', () => {
  it('new mode: Save is disabled until a non-blank title is typed', () => {
    mount();
    expect(screen.getByRole('button', { name: 'Save template' })).toBeDisabled();
    fireEvent.change(screen.getByLabelText('Title'), { target: { value: '   ' } });
    expect(screen.getByRole('button', { name: 'Save template' })).toBeDisabled();
  });

  it('creates a template with trimmed fields and omits empty optionals', async () => {
    vi.mocked(savePromptTemplate).mockResolvedValue({ name: 'AP-9', version: 1 } as never);
    const { onSaved, onOpenChange } = mount();
    fireEvent.change(screen.getByLabelText('Title'), { target: { value: '  Hello  ' } });
    click('Save template');
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
    expect(savePromptTemplate).toHaveBeenCalledWith({
      prompt_body: 'BODY',
      title: 'Hello',
      description: undefined,
      visibility: 'Private',
      category: undefined,
      tags: undefined,
    });
    expect(onSaved).toHaveBeenCalledWith({ mode: 'new', name: 'AP-9', title: 'Hello', version: 1 });
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it('a failed save toasts, keeps the dialog open and re-enables the button', async () => {
    vi.mocked(savePromptTemplate).mockRejectedValue(new Error('denied'));
    const { onOpenChange, onSaved } = mount();
    fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'T' } });
    click('Save template');
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(toast.error.mock.calls[0][0]).toMatch(/Failed to save template/);
    expect(onSaved).not.toHaveBeenCalled();
    expect(onOpenChange).not.toHaveBeenCalledWith(false);
    expect(screen.getByRole('button', { name: 'Save template' })).toBeEnabled();
  });

  it('category load failure is non-blocking', async () => {
    vi.mocked(getCategories).mockRejectedValue(new Error('x'));
    mount();
    await waitFor(() => expect(getCategories).toHaveBeenCalled());
    expect(screen.getByLabelText('Title')).toBeInTheDocument();
  });

  it('does not load categories while closed', () => {
    render(<SaveTemplateDialog open={false} onOpenChange={vi.fn()} promptBody="b" />);
    expect(getCategories).not.toHaveBeenCalled();
  });

  it('with a loaded template, defaults to new-version and does not need a title', async () => {
    vi.mocked(createAgentPromptNewVersion).mockResolvedValue({ name: 'AP-1', version: 3 } as never);
    const { onSaved } = mount({ loadedTemplate: loaded });
    click('Save as new version');
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
    expect(createAgentPromptNewVersion).toHaveBeenCalledWith('AP-1', 'BODY', undefined, undefined);
    expect(onSaved).toHaveBeenCalledWith({ mode: 'version', name: 'AP-1', title: 'Greeting', version: 3 });
  });

  it('update mode sends only the changed fields', async () => {
    vi.mocked(updateAgentPrompt).mockResolvedValue({ name: 'AP-1', title: 'Greeting', version: 2 } as never);
    const { onSaved } = mount({ loadedTemplate: loaded });
    fireEvent.click(screen.getByRole('radio', { name: /Update this template/ }));
    click('Update template');
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
    expect(updateAgentPrompt).toHaveBeenCalledWith('AP-1', { prompt_body: 'BODY' });
  });

  it('fork mode hides the description and forwards the optional title', async () => {
    vi.mocked(forkAgentPrompt).mockResolvedValue({ name: 'AP-2', version: 1 } as never);
    const { onSaved } = mount({ loadedTemplate: loaded });
    fireEvent.click(screen.getByRole('radio', { name: /Fork as new template/ }));
    expect(screen.queryByLabelText('Description')).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'Copy' } });
    click('Fork template');
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
    expect(forkAgentPrompt).toHaveBeenCalledWith('AP-1', 'Copy');
  });

  it('switching to "new" with a loaded template re-requires a title and shows visibility fields', () => {
    mount({ loadedTemplate: loaded });
    fireEvent.click(screen.getByRole('radio', { name: /Save as new template/ }));
    expect(screen.getByRole('button', { name: 'Save template' })).toBeDisabled();
    expect(screen.getByLabelText('Tags')).toBeInTheDocument();
  });

  it('Cancel closes without saving', () => {
    const { onOpenChange } = mount();
    click('Cancel');
    expect(onOpenChange).toHaveBeenCalledWith(false);
    expect(savePromptTemplate).not.toHaveBeenCalled();
  });
});
