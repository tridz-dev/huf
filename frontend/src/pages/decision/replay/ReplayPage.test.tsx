// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import ReplayPage from './ReplayPage';

const api = vi.hoisted(() => ({
  listPolicyVersions: vi.fn(),
  listDecisionCalls: vi.fn(),
  replayPolicy: vi.fn(),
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

describe('ReplayPage', () => {
  it('calls replay_policy with the chosen call and version', async () => {
    api.listPolicyVersions.mockResolvedValue({ versions: [{ name: 'p_v1', version: 1, status: 'Published', is_active: true }] });
    api.listDecisionCalls.mockResolvedValue({ rows: [{ name: 'DC-1', status: 'success', started_at: '2026-01-01 10:00:00', confidence: 0.9 }] });
    api.replayPolicy.mockResolvedValue({
      replay_decision_call: 'DC-2',
      result: { status: 'answered', response: { answers: { q1: { value: 'a', confidence: 0.9 } } } },
    });
    render(
      <MemoryRouter initialEntries={['/decision-policies/p/replay']}>
        <Routes><Route path="/decision-policies/:name/replay" element={<ReplayPage />} /></Routes>
      </MemoryRouter>,
    );
    await userEvent.selectOptions(await screen.findByLabelText('Recorded call'), 'DC-1');
    await userEvent.click(screen.getByRole('button', { name: 'Replay' }));
    expect(api.replayPolicy).toHaveBeenCalledWith({ decision_call: 'DC-1', target_policy_version: 'p_v1' });
    expect(await screen.findByText('Open the replayed call')).toBeTruthy();
    expect(screen.queryByText('DC-2')).toBeNull();
  });

  it('labels recorded calls without raw ids and explains a missing stored state', async () => {
    api.listPolicyVersions.mockResolvedValue({ versions: [{ name: 'p_v1', version: 1, status: 'Published', is_active: true }] });
    api.listDecisionCalls.mockResolvedValue({ rows: [{ name: 'decision-6dd2ad89c6fb', status: 'failed', started_at: '2026-01-01 10:00:00' }] });
    api.replayPolicy.mockRejectedValue(new Error('Decision Call x has no stored state_snapshot to replay -- store_state disabled'));
    render(
      <MemoryRouter initialEntries={['/decision-policies/p/replay']}>
        <Routes><Route path="/decision-policies/:name/replay" element={<ReplayPage />} /></Routes>
      </MemoryRouter>,
    );
    const picker = await screen.findByLabelText('Recorded call');
    expect(picker.textContent).not.toContain('decision-6dd2ad89c6fb');
    expect(picker.textContent).toContain('Failed');
    await userEvent.selectOptions(picker, 'decision-6dd2ad89c6fb');
    await userEvent.click(screen.getByRole('button', { name: 'Replay' }));
    expect((await screen.findByRole('alert')).textContent).toContain('Store state');
  });
});
