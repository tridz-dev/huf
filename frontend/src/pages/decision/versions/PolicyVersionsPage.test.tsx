// @vitest-environment jsdom
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import PolicyVersionsPage from './PolicyVersionsPage';

const api = vi.hoisted(() => ({
  listPolicyVersions: vi.fn(),
  diffPolicyVersions: vi.fn(),
  setActiveVersion: vi.fn(),
}));
vi.mock('@/services/decision/decisionApi', () => api);
vi.mock('@/components/decision/policy/PickSelect', () => ({
  PickSelect: ({ label, value, onChange, options }: { label: string; value: string; onChange: (v: string) => void; options: { value: string; label: string }[] }) => (
    <select aria-label={label} value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">-</option>
      {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
    </select>
  ),
}));
vi.mock('@/layouts/PageFrame', () => ({ PageFrame: ({ children }: { children: React.ReactNode }) => <div>{children}</div> }));
vi.mock('@/components/decision/RuntimeDisabledBanner', () => ({ RuntimeDisabledBanner: () => null }));
vi.mock('@/contexts/PermissionsContext', () => ({ usePermissions: () => ({ hasCapability: () => true }) }));
vi.mock('sonner', () => ({ toast: { success: vi.fn() } }));

const versions = [
  { name: 'p_v1', version: 1, status: 'Published', is_active: true },
  { name: 'p_v0', version: 0, status: 'Retired', is_active: false },
];

function renderPage() {
  return render(
    <MemoryRouter initialEntries={['/decision-policies/p/versions']}>
      <Routes>
        <Route path="/decision-policies/:name/versions" element={<PolicyVersionsPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('PolicyVersionsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.listPolicyVersions.mockResolvedValue({ policy: 'p', active_version: 'p_v1', versions });
  });

  it('rolls back to an older version', async () => {
    api.setActiveVersion.mockResolvedValue({ active_version: 'p_v0' });
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Roll back to this' }));
    expect(api.setActiveVersion).not.toHaveBeenCalled();
    await userEvent.click(await screen.findByRole('button', { name: 'Roll back' }));
    expect(api.setActiveVersion).toHaveBeenCalledWith('p', 'p_v0');
  });

  it('shows a diff table', async () => {
    api.diffPolicyVersions.mockResolvedValue([{ path: 'minimum_confidence', before: 0.5, after: 0.7 }]);
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Compare' }));
    await waitFor(() => expect(screen.getByText('minimum_confidence')).toBeTruthy());
    expect(api.diffPolicyVersions).toHaveBeenCalledWith('p', 'p_v1', 'draft');
  });
});
