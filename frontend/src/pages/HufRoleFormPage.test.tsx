// @vitest-environment jsdom
import '@testing-library/jest-dom/vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  access: { canCreate: false, canWrite: false, canDelete: false, isLoading: false },
  getHufRoles: vi.fn(),
  getCapabilitiesCatalogue: vi.fn(),
  createHufRole: vi.fn(),
  updateHufRole: vi.fn(),
}));

vi.mock('@/hooks/permissions/useResourceAccess', () => ({
  useResourceAccess: () => mocks.access,
}));
vi.mock('@/services/permissionsApi', () => ({
  getHufRoles: mocks.getHufRoles,
  getCapabilitiesCatalogue: mocks.getCapabilitiesCatalogue,
  createHufRole: mocks.createHufRole,
  updateHufRole: mocks.updateHufRole,
}));
vi.mock('@/layouts/UnifiedLayout', () => ({
  UnifiedLayout: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}));
vi.mock('@/components/ui/multi-select-combobox', () => ({
  MultiSelectCombobox: ({
    options,
    values,
    disabled,
    placeholder,
  }: {
    options: { value: string; label: string }[];
    values: string[];
    disabled: boolean;
    placeholder: string;
  }) => (
    <div data-testid="capability-selector" data-disabled={disabled}>
      <span>{placeholder}</span>
      <ul>
        {options.map((option) => (
          <li key={option.value}>
            {values.includes(option.value) ? 'Selected: ' : ''}
            {option.label}
          </li>
        ))}
      </ul>
    </div>
  ),
}));
vi.mock('sonner', () => ({ toast: { error: vi.fn(), success: vi.fn() } }));

import { HufRoleFormPage } from './HufRoleFormPage';

const supportRole = {
  role_name: 'Support Lead',
  description: 'Handles support cases',
  is_system_role: 0,
  frappe_role: 'Huf User',
  capabilities: ['chat.use', 'users.manage'],
};

const managers = { canCreate: true, canWrite: true, canDelete: true, isLoading: false };

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/roles/:id" element={<HufRoleFormPage />} />
      </Routes>
    </MemoryRouter>
  );
}

describe('HufRoleFormPage role permissions', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocks.access = { canCreate: false, canWrite: false, canDelete: false, isLoading: false };
    mocks.getHufRoles.mockResolvedValue([supportRole]);
    mocks.getCapabilitiesCatalogue.mockResolvedValue({
      'chat.use': 'Use chat',
      'users.manage': 'Manage users',
    });
    mocks.updateHufRole.mockResolvedValue(supportRole);
    mocks.createHufRole.mockResolvedValue({ ...supportRole, role_name: 'New Support' });
  });
  afterEach(cleanup);

  it('shows existing capability IDs read-only to a role reader without loading the privileged catalogue', async () => {
    renderAt('/roles/Support%20Lead');

    expect(await screen.findByRole('list', { name: 'Assigned capabilities' })).toHaveTextContent(
      'chat.use'
    );
    expect(screen.getByRole('list', { name: 'Assigned capabilities' })).toHaveTextContent(
      'users.manage'
    );
    expect(screen.getByLabelText('Description')).toBeDisabled();
    expect(screen.queryByRole('button', { name: 'Save changes' })).not.toBeInTheDocument();
    expect(mocks.getCapabilitiesCatalogue).not.toHaveBeenCalled();
    fireEvent.submit(screen.getByRole('textbox', { name: 'Description' }).closest('form')!);
    expect(mocks.updateHufRole).not.toHaveBeenCalled();
  });

  it('waits for permission state before enabling role editing or requesting the catalogue', async () => {
    mocks.access = { canCreate: false, canWrite: false, canDelete: false, isLoading: true };
    const view = renderAt('/roles/Support%20Lead');

    expect(await screen.findByRole('list', { name: 'Assigned capabilities' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Save changes' })).not.toBeInTheDocument();
    expect(mocks.getCapabilitiesCatalogue).not.toHaveBeenCalled();

    mocks.access = managers;
    view.rerender(
      <MemoryRouter initialEntries={['/roles/Support%20Lead']}>
        <Routes>
          <Route path="/roles/:id" element={<HufRoleFormPage />} />
        </Routes>
      </MemoryRouter>
    );

    expect(await screen.findByRole('button', { name: 'Save changes' })).toBeInTheDocument();
    await waitFor(() => expect(mocks.getCapabilitiesCatalogue).toHaveBeenCalledTimes(1));
  });

  it('keeps manager editing and save behavior', async () => {
    mocks.access = managers;
    renderAt('/roles/Support%20Lead');

    expect(await screen.findByRole('button', { name: 'Save changes' })).toBeInTheDocument();
    expect(await screen.findByText('Selected: Use chat')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));

    await waitFor(() =>
      expect(mocks.updateHufRole).toHaveBeenCalledWith(
        'Support Lead',
        ['chat.use', 'users.manage'],
        'Handles support cases'
      )
    );
  });

  it('keeps manager editing enabled when the capability catalogue is unavailable', async () => {
    mocks.access = managers;
    mocks.getCapabilitiesCatalogue.mockResolvedValue({});
    renderAt('/roles/Support%20Lead');

    expect(await screen.findByRole('button', { name: 'Save changes' })).toBeInTheDocument();
    await screen.findByTestId('capability-selector');
    expect(screen.getByTestId('capability-selector')).toHaveAttribute('data-disabled', 'false');
  });

  it('keeps manager role creation enabled', async () => {
    mocks.access = managers;
    mocks.getHufRoles.mockResolvedValue([]);
    renderAt('/roles/new');

    fireEvent.change(await screen.findByLabelText('Role name'), { target: { value: 'New Support' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create role' }));

    await waitFor(() =>
      expect(mocks.createHufRole).toHaveBeenCalledWith('New Support', '', [])
    );
  });

  it('keeps system roles read-only for managers', async () => {
    mocks.access = managers;
    mocks.getHufRoles.mockResolvedValue([{ ...supportRole, is_system_role: 1 }]);
    renderAt('/roles/Support%20Lead');

    expect(await screen.findByText(/System role — capabilities are fixed/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Save changes' })).not.toBeInTheDocument();
    expect(mocks.getCapabilitiesCatalogue).toHaveBeenCalledTimes(1);
    await screen.findByTestId('capability-selector');
    expect(screen.getByTestId('capability-selector')).toHaveAttribute('data-disabled', 'true');
  });
});
