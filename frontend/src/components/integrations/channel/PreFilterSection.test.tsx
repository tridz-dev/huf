// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { PreFilterSection } from './PreFilterSection';
import type { GatewayDoc } from '@/services/gatewayApi';

const getAgentSettings = vi.fn();
let capable = true;

vi.mock('@/components/flow/forms/decision/PolicyPicker', () => ({
  PolicyPicker: ({ value, onChange }: { value: string; onChange: (v: string) => void }) => (
    <button data-testid="picker" onClick={() => onChange('triage')}>picker:{value}</button>
  ),
}));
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
  });

  it('renders nothing and loads no policies while the kill switch is off', async () => {
    getAgentSettings.mockResolvedValue({ decision_runtime_enabled: 0 });
    render(<PreFilterSection gateway={gateway} onChange={vi.fn()} />);
    await waitFor(() => expect(getAgentSettings).toHaveBeenCalled());
    expect(screen.queryByText('Decision pre-filter')).toBeNull();
    expect(screen.queryByTestId('picker')).toBeNull();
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

  it('picking a policy sets it and starts in Shadow', async () => {
    getAgentSettings.mockResolvedValue({ decision_runtime_enabled: 1 });
    const onChange = vi.fn();
    render(<PreFilterSection gateway={gateway} onChange={onChange} />);
    fireEvent.click(await screen.findByTestId('picker'));
    expect(onChange).toHaveBeenCalledWith({ pre_filter_policy: 'triage', pre_filter_mode: 'Shadow' });
  });

  it('explains the mode and can remove the pre-filter', async () => {
    getAgentSettings.mockResolvedValue({ decision_runtime_enabled: 1 });
    const onChange = vi.fn();
    const gw = { ...gateway, pre_filter_policy: 'triage', pre_filter_mode: 'Shadow' } as GatewayDoc;
    render(<PreFilterSection gateway={gw} onChange={onChange} />);
    expect((await screen.findByTestId('pre-filter-mode-help')).textContent).toContain('Shadow');
    fireEvent.click(screen.getByText('Remove pre-filter'));
    expect(onChange).toHaveBeenCalledWith({ pre_filter_policy: '', pre_filter_mode: 'Off' });
  });
});
