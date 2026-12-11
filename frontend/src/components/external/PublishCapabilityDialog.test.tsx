// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

const api = vi.hoisted(() => ({ listTargets: vi.fn(), publishCapability: vi.fn() }));
vi.mock('@/services/external/capabilityApi', async (orig) => ({ ...(await orig<object>()), ...api }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock('@/components/ui/select', async () => (await import('./testUtils')).nativeSelectModule());

import { PublishCapabilityDialog } from './PublishCapabilityDialog';
import { validatePublishForm, type PublishFormValues } from './publishForm';

const base: PublishFormValues = {
  capability_key: 'orders.lookup', title: 'Order lookup', description: '', target_type: 'Flow', target_name: 'F1',
  input_schema: '', output_schema: '', requires_approval: 'Always', visibility: 'Private',
};

describe('validatePublishForm', () => {
  it('accepts a complete form', () => expect(validatePublishForm(base)).toEqual({}));
  it('flags a bad name, missing title and source', () => {
    const e = validatePublishForm({ ...base, capability_key: 'Bad Name', title: ' ', target_name: '' });
    expect(Object.keys(e).sort()).toEqual(['capability_key', 'target_name', 'title']);
  });
  it('flags invalid schemas', () => {
    const e = validatePublishForm({ ...base, input_schema: '{"type":"string"}', output_schema: '{' });
    expect(e.input_schema).toMatch(/object/);
    expect(e.output_schema).toMatch(/JSON/);
  });
});

describe('PublishCapabilityDialog', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.listTargets.mockResolvedValue([{ value: 'P1', label: 'Order procedure' }]);
    api.publishCapability.mockResolvedValue({ name: 'CAP-1' });
  });

  it('shows validation errors and does not call the server for an invalid form', async () => {
    const onPublished = vi.fn();
    render(<PublishCapabilityDialog open onOpenChange={() => {}} onPublished={onPublished} />);
    await userEvent.click(screen.getByRole('button', { name: 'Publish' }));
    expect(await screen.findByText(/Use lowercase letters/)).toBeInTheDocument();
    expect(screen.getByText('Give the capability a title.')).toBeInTheDocument();
    expect(screen.getByText('Choose a procedure to publish.')).toBeInTheDocument();
    expect(api.publishCapability).not.toHaveBeenCalled();
  });

  it('rejects a malformed input schema', async () => {
    render(<PublishCapabilityDialog open onOpenChange={() => {}} onPublished={() => {}} />);
    await userEvent.type(screen.getByLabelText(/^Input schema/), 'not json');
    await userEvent.click(screen.getByRole('button', { name: 'Publish' }));
    expect(await screen.findByText(/Not valid JSON/)).toBeInTheDocument();
    expect(api.publishCapability).not.toHaveBeenCalled();
  });

  it('publishes a valid capability, off by default, and reports it', async () => {
    const onPublished = vi.fn();
    const onOpenChange = vi.fn();
    render(<PublishCapabilityDialog open onOpenChange={onOpenChange} onPublished={onPublished} />);
    await waitFor(() => expect(api.listTargets).toHaveBeenCalledWith('Procedure'));
    await userEvent.selectOptions(await screen.findByRole('combobox', { name: 'Choice' }), 'P1');
    await userEvent.type(screen.getByLabelText(/^Name/), 'orders.lookup');
    await userEvent.type(screen.getByLabelText(/^Title/), 'Order lookup');
    await userEvent.click(screen.getByRole('button', { name: 'Publish' }));
    await waitFor(() => expect(api.publishCapability).toHaveBeenCalledTimes(1));
    expect(api.publishCapability.mock.calls[0][0]).toMatchObject({
      capability_key: 'orders.lookup', target_type: 'Procedure', target_name: 'P1', requires_approval: 'Always', visibility: 'Private',
    });
    expect(onPublished).toHaveBeenCalled();
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it('shows a server refusal and stays open', async () => {
    api.publishCapability.mockRejectedValue(new Error('Only a Huf Admin can publish'));
    const onOpenChange = vi.fn();
    render(<PublishCapabilityDialog open onOpenChange={onOpenChange} onPublished={() => {}} />);
    await userEvent.selectOptions(await screen.findByRole('combobox', { name: 'Choice' }), 'P1');
    await userEvent.type(screen.getByLabelText(/^Name/), 'a');
    await userEvent.type(screen.getByLabelText(/^Title/), 'A');
    await userEvent.click(screen.getByRole('button', { name: 'Publish' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/Only a Huf Admin/);
    expect(onOpenChange).not.toHaveBeenCalledWith(false);
  });

  it('keeps the footer outside the scrolling body so it stays visible', () => {
    render(<PublishCapabilityDialog open onOpenChange={() => {}} onPublished={() => {}} />);
    const dialog = screen.getByTestId('publish-dialog');
    const body = screen.getByTestId('publish-dialog-body');
    const footer = screen.getByTestId('publish-dialog-footer');
    expect(dialog.className).toContain('flex-col');
    expect(dialog.className).toContain('overflow-hidden');
    expect(body.className).toContain('overflow-y-auto');
    expect(body.className).toContain('min-h-0');
    expect(footer.className).toContain('shrink-0');
    expect(body.contains(footer)).toBe(false);
    expect(dialog.contains(footer)).toBe(true);
  });
});
