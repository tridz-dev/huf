// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

const perms = vi.hoisted(() => ({ manage: true }));
vi.mock('@/contexts/PermissionsContext', () => ({
  usePermissions: () => ({ hasCapability: () => perms.manage }),
}));

import { ProviderKeyNotice } from './ProviderKeyNotice';

const show = (provider: string | null) =>
  render(<MemoryRouter><ProviderKeyNotice provider={provider} /></MemoryRouter>);

describe('ProviderKeyNotice', () => {
  it('asks admins to reconnect a disconnected HUF Inference, with a Providers link', () => {
    perms.manage = true;
    show('HUF Inference');
    expect(screen.getByTestId('provider-key-notice').textContent).toContain('HUF Inference is disconnected. Reconnect it in Providers.');
    expect(screen.getByRole('link', { name: 'Providers' }).getAttribute('href')).toBe('/providers');
    expect(screen.queryByText(/no API key saved/)).toBeNull();
  });

  it('tells non-admins to ask their admin to reconnect', () => {
    perms.manage = false;
    show('HUF Inference');
    expect(screen.getByText(/HUF Inference is disconnected/)).toBeTruthy();
    expect(screen.getByText(/Ask your admin to reconnect it/)).toBeTruthy();
    expect(screen.queryByRole('link')).toBeNull();
  });

  it('keeps the generic add-a-key copy for other providers', () => {
    perms.manage = true;
    show('OpenAI');
    expect(screen.getByText('Add a provider key to start chatting')).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Add a provider key' })).toBeTruthy();
  });
});
