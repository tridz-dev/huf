// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';

const api = vi.hoisted(() => ({ getPublishingStatus: vi.fn(), listCapabilities: vi.fn(), listCapabilityRequests: vi.fn() }));
vi.mock('@/services/external/capabilityApi', async (orig) => ({ ...(await orig<object>()), ...api }));

import { ExternalCapabilitiesTab } from './ExternalCapabilitiesTab';
import { resetResources, status } from './testUtils';

beforeEach(() => {
  resetResources();
  api.listCapabilities.mockResolvedValue([]);
  api.listCapabilityRequests.mockResolvedValue({ requests: [], scope: 'own' });
});

describe('ExternalCapabilitiesTab', () => {
  it('shows the off-by-default banner when the site setting is off', async () => {
    api.getPublishingStatus.mockResolvedValue(status({ enabled: false }));
    render(<ExternalCapabilitiesTab />);
    const banner = await screen.findByTestId('publishing-disabled-banner');
    expect(banner).toHaveTextContent('Publishing is off for this site');
    expect(banner).toHaveTextContent('huf_mcp_published_capabilities');
  });

  it('hides the banner when publishing is on', async () => {
    api.getPublishingStatus.mockResolvedValue(status({ enabled: true }));
    render(<ExternalCapabilitiesTab />);
    expect(await screen.findByText('Nothing published yet')).toBeInTheDocument();
    expect(screen.queryByTestId('publishing-disabled-banner')).toBeNull();
  });

  it('opens on the approvals when asked to', async () => {
    api.getPublishingStatus.mockResolvedValue(status());
    render(<ExternalCapabilitiesTab view="approvals" />);
    expect(await screen.findByText('No requests waiting')).toBeInTheDocument();
  });

  it('shows an error when the status cannot be loaded', async () => {
    api.getPublishingStatus.mockRejectedValue(new Error('down'));
    render(<ExternalCapabilitiesTab />);
    expect(await screen.findByText('Could not load publishing status')).toBeInTheDocument();
  });
});
