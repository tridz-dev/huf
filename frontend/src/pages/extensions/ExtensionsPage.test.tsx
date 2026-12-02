// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { CatalogueEntry, CatalogueResponse } from '@/services/extensions/extensionsApi';

const entry = (o: Partial<CatalogueEntry>): CatalogueEntry => ({
  id: 'a.b', type: 'integration_package', version: '1.0.0', revoked: false, compatible: true,
  installable: true, installed_version: null, installed_status: null, publisher: 'p', ...o,
});
const state: { cat: CatalogueResponse } = { cat: { configured: true, plugins: [], install_mode: 'warn_unsigned', installs_enabled: true } };
const install = vi.fn(() => Promise.resolve({}));
vi.mock('@/services/extensions/extensionsApi', () => ({
  getCatalogue: vi.fn(() => Promise.resolve(state.cat)),
  getInstalledPlugins: vi.fn(() => Promise.resolve([{ name: 'x.y', plugin_type: 'integration_package', version: '1.0.0', status: 'Pending Approval', source: 'catalogue' }])),
  installFromCatalogue: (...a: unknown[]) => (install as (...x: unknown[]) => unknown)(...a),
  approveCapabilities: vi.fn(() => Promise.resolve({})),
  uninstallExtension: vi.fn(() => Promise.resolve({})),
}));
vi.mock('@/layouts/PageFrame', () => ({ PageFrame: ({ title, children }: { title: string; children: React.ReactNode }) => <div><h1>{title}</h1>{children}</div> }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import { ExtensionsPage, blockedReason } from './ExtensionsPage';

describe('blockedReason', () => {
  it('explains each blocked state and allows the clean case', () => {
    expect(blockedReason(entry({ revoked: true }), true)).toMatch(/Withdrawn/);
    expect(blockedReason(entry({ installable: false }), true)).toMatch(/Not installable/);
    expect(blockedReason(entry({ compatible: false }), true)).toMatch(/different version/);
    expect(blockedReason(entry({}), false)).toMatch(/turned off/);
    expect(blockedReason(entry({}), true)).toBeNull();
  });
});

describe('ExtensionsPage', () => {
  beforeEach(() => {
    install.mockClear();
    vi.stubGlobal('confirm', vi.fn(() => true));
    window.confirm = vi.fn(() => true);
  });

  it('shows an empty state when no catalogue is configured', async () => {
    state.cat = { configured: false, plugins: [], install_mode: 'warn_unsigned', installs_enabled: false };
    render(<ExtensionsPage />);
    expect(await screen.findByText(/No extension catalogue/)).toBeTruthy();
    expect(screen.getByText('Approve access')).toBeTruthy();
  });

  it('disables install for revoked and incompatible entries, installs a good one', async () => {
    state.cat = { configured: true, install_mode: 'warn_unsigned', installs_enabled: true, plugins: [
      entry({ id: 'good.one' }), entry({ id: 'bad.rev', revoked: true }), entry({ id: 'bad.inc', compatible: false }),
    ] };
    render(<ExtensionsPage />);
    await screen.findByTestId('catalogue-good.one');
    const btn = (id: string) => screen.getByTestId(`catalogue-${id}`).querySelector('button') as HTMLButtonElement | null;
    expect(btn('bad.rev')?.disabled).toBe(true);
    expect(btn('bad.inc')?.disabled).toBe(true);
    fireEvent.click(btn('good.one')!);
    await waitFor(() => expect(install).toHaveBeenCalledWith('good.one', false));
  });

  it('asks for unsigned approval when the entry has no publisher or signature', async () => {
    state.cat = { configured: true, install_mode: 'warn_unsigned', installs_enabled: true, plugins: [entry({ id: 'u.n', publisher: undefined })] };
    render(<ExtensionsPage />);
    await screen.findByTestId('catalogue-u.n');
    fireEvent.click(screen.getByTestId('catalogue-u.n').querySelector('button')!);
    await waitFor(() => expect(install).toHaveBeenCalledWith('u.n', true));
  });

  it('does not install when the admin cancels', async () => {
    state.cat = { configured: true, install_mode: 'warn_unsigned', installs_enabled: true, plugins: [entry({ id: 'c.c' })] };
    window.confirm = vi.fn(() => false);
    render(<ExtensionsPage />);
    await screen.findByTestId('catalogue-c.c');
    fireEvent.click(screen.getByTestId('catalogue-c.c').querySelector('button')!);
    expect(install).not.toHaveBeenCalled();
  });
});
