// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

const api = vi.hoisted(() => ({
  listCapabilities: vi.fn(), setCapabilityEnabled: vi.fn(), deleteCapability: vi.fn(), getCapability: vi.fn(),
  saveCapabilityClients: vi.fn(), listClientOptions: vi.fn(), listTargets: vi.fn(), publishCapability: vi.fn(),
}));
vi.mock('@/services/external/capabilityApi', async (orig) => ({ ...(await orig<object>()), ...api }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock('@/components/ui/select', async () => (await import('./testUtils')).nativeSelectModule());

import { PublishedCapabilitiesPanel } from './PublishedCapabilitiesPanel';
import { cap, resetResources, status } from './testUtils';

beforeEach(() => {
  resetResources();
  api.listCapabilities.mockResolvedValue([cap(), cap({ name: 'CAP-2', capability_key: 'kb.search', title: 'Search', enabled: 0, target_type: 'Knowledge', requires_approval: 'Never', input_schema: null })]);
  api.setCapabilityEnabled.mockResolvedValue(undefined);
  api.deleteCapability.mockResolvedValue(undefined);
  api.listClientOptions.mockResolvedValue([{ type: 'Huf API Key', value: 'key-1', label: 'CLI key' }]);
  api.listTargets.mockResolvedValue([{ value: 'Order procedure', label: 'Order procedure' }]);
});

describe('PublishedCapabilitiesPanel', () => {
  it('lists capabilities with kind, approval, schema summary and enabled state', async () => {
    render(<PublishedCapabilitiesPanel status={status()} />);
    const row = await screen.findByTestId('capability-row-orders.lookup');
    expect(row).toHaveTextContent('Order lookup');
    expect(row).toHaveTextContent('Procedure');
    expect(row).toHaveTextContent('Required');
    expect(row).toHaveTextContent('2 fields (1 required)');
    expect(screen.getByRole('switch', { name: 'Disable orders.lookup' })).toBeChecked();
    const second = screen.getByTestId('capability-row-kb.search');
    expect(second).toHaveTextContent('Not required');
    expect(second).toHaveTextContent('not set');
    expect(screen.getByRole('switch', { name: 'Enable kb.search' })).not.toBeChecked();
  });

  it('shows an empty state', async () => {
    api.listCapabilities.mockResolvedValue([]);
    render(<PublishedCapabilitiesPanel status={status()} />);
    expect(await screen.findByText('Nothing published yet')).toBeInTheDocument();
  });

  it('shows an error state when loading fails', async () => {
    api.listCapabilities.mockRejectedValue(new Error('boom'));
    render(<PublishedCapabilitiesPanel status={status()} />);
    expect(await screen.findByText('Could not load published capabilities')).toBeInTheDocument();
  });

  it('enables and disables a capability', async () => {
    render(<PublishedCapabilitiesPanel status={status()} />);
    await userEvent.click(await screen.findByRole('switch', { name: 'Enable kb.search' }));
    await waitFor(() => expect(api.setCapabilityEnabled).toHaveBeenCalledWith('CAP-2', true));
  });

  it('deletes only after confirmation', async () => {
    render(<PublishedCapabilitiesPanel status={status()} />);
    await userEvent.click(await screen.findByRole('button', { name: 'Delete orders.lookup' }));
    expect(api.deleteCapability).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(api.deleteCapability).toHaveBeenCalledWith('CAP-1'));
  });

  it('hides publish, delete and toggling for a user who cannot manage', async () => {
    render(<PublishedCapabilitiesPanel status={status({ can_manage: false })} />);
    await screen.findByTestId('capability-row-orders.lookup');
    expect(screen.queryByRole('button', { name: /Publish capability/ })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Delete orders.lookup' })).toBeNull();
    expect(screen.getByRole('switch', { name: 'Disable orders.lookup' })).toBeDisabled();
  });

  it('adds and removes an authorized client', async () => {
    api.getCapability.mockResolvedValue(cap({ clients: [{ client_type: 'Huf API Key', client_ref: 'old-key' }] }));
    api.saveCapabilityClients.mockResolvedValue(undefined);
    render(<PublishedCapabilitiesPanel status={status()} />);
    await userEvent.click(await screen.findByRole('button', { name: 'Clients for orders.lookup' }));
    expect(await screen.findByText('old-key')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Remove old-key' }));
    await userEvent.type(screen.getByLabelText('API key name'), 'key-1');
    await userEvent.click(screen.getByRole('button', { name: 'Add client' }));
    await userEvent.click(screen.getByRole('button', { name: 'Save clients' }));
    await waitFor(() =>
      expect(api.saveCapabilityClients).toHaveBeenCalledWith('CAP-1', [{ client_type: 'Huf API Key', client_ref: 'key-1' }]),
    );
  });

  it('rejects a duplicate client', async () => {
    api.getCapability.mockResolvedValue(cap({ clients: [{ client_type: 'Huf API Key', client_ref: 'k' }] }));
    render(<PublishedCapabilitiesPanel status={status()} />);
    await userEvent.click(await screen.findByRole('button', { name: 'Clients for orders.lookup' }));
    await userEvent.type(await screen.findByLabelText('API key name'), 'k');
    await userEvent.click(screen.getByRole('button', { name: 'Add client' }));
    expect(await screen.findByText('That client is already authorized.')).toBeInTheDocument();
    expect(api.saveCapabilityClients).not.toHaveBeenCalled();
  });

  it('hints, without blocking, when the API key name is not in the known list', async () => {
    api.getCapability.mockResolvedValue(cap({ clients: [] }));
    api.saveCapabilityClients.mockResolvedValue(undefined);
    render(<PublishedCapabilitiesPanel status={status()} />);
    await userEvent.click(await screen.findByRole('button', { name: 'Clients for orders.lookup' }));
    const input = await screen.findByLabelText('API key name');
    await waitFor(() => expect(api.listClientOptions).toHaveBeenCalled());
    await userEvent.type(input, 'key-1');
    expect(screen.queryByTestId('unknown-key-hint')).toBeNull();
    await userEvent.clear(input);
    await userEvent.type(input, 'mystery');
    expect(await screen.findByTestId('unknown-key-hint')).toHaveTextContent(
      'No API key with this name was found; it will be saved anyway.',
    );
    await userEvent.click(screen.getByRole('button', { name: 'Add client' }));
    expect(screen.queryByTestId('unknown-key-hint')).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: 'Save clients' }));
    await waitFor(() =>
      expect(api.saveCapabilityClients).toHaveBeenCalledWith('CAP-1', [{ client_type: 'Huf API Key', client_ref: 'mystery' }]),
    );
  });

  it('reloads the list after enabling and after deleting', async () => {
    render(<PublishedCapabilitiesPanel status={status()} />);
    await screen.findByTestId('capability-row-orders.lookup');
    const base = api.listCapabilities.mock.calls.length;
    await userEvent.click(screen.getByRole('switch', { name: 'Disable orders.lookup' }));
    await waitFor(() => expect(api.listCapabilities.mock.calls.length).toBeGreaterThan(base));
    const mid = api.listCapabilities.mock.calls.length;
    await userEvent.click(screen.getByRole('button', { name: 'Delete orders.lookup' }));
    await userEvent.click(screen.getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(api.listCapabilities.mock.calls.length).toBeGreaterThan(mid));
  });
});
