// @vitest-environment jsdom
import { render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { PreFilterSection } from './PreFilterSection';
import type { GatewayDoc } from '@/services/gatewayApi';

const getAgentSettings = vi.fn();
const get = vi.fn();
let capable = true;

vi.mock('@/lib/frappe-sdk', () => ({ call: { get: (...a: unknown[]) => get(...a) } }));
vi.mock('@/contexts/PermissionsContext', () => ({
  usePermissions: () => ({ hasCapability: () => capable }),
}));
vi.mock('@/services/agentSettingsApi', () => ({
  getAgentSettings: (...a: unknown[]) => getAgentSettings(...a),
}));

const gateway = { name: 'g1', provider: 'Telegram' } as GatewayDoc;

describe('PreFilterSection', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    capable = true;
    get.mockResolvedValue({ message: [] });
  });

  it('renders nothing and loads no policies while the kill switch is off', async () => {
    getAgentSettings.mockResolvedValue({ decision_runtime_enabled: 0 });
    render(<PreFilterSection gateway={gateway} onChange={vi.fn()} />);
    await waitFor(() => expect(getAgentSettings).toHaveBeenCalled());
    expect(screen.queryByText('Decision pre-filter')).toBeNull();
    expect(get).not.toHaveBeenCalled();
  });

  it('shows the section when enabled and permitted', async () => {
    getAgentSettings.mockResolvedValue({ decision_runtime_enabled: 1 });
    render(<PreFilterSection gateway={gateway} onChange={vi.fn()} />);
    expect(await screen.findByText('Decision pre-filter')).toBeTruthy();
  });

  it('stays hidden without the decision.run capability', async () => {
    capable = false;
    getAgentSettings.mockResolvedValue({ decision_runtime_enabled: 1 });
    render(<PreFilterSection gateway={gateway} onChange={vi.fn()} />);
    await waitFor(() => expect(getAgentSettings).toHaveBeenCalled());
    expect(screen.queryByText('Decision pre-filter')).toBeNull();
  });
});
