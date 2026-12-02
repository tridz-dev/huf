// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('@/contexts/FlowContext', async () => (await import('./formTestKit')).contextMock());
vi.mock('@/hooks/flow/useFlowPermissions', async () => (await import('./formTestKit')).permissionsMock());
vi.mock('@/services/flow/catalogApi', async () => (await import('./formTestKit')).catalogMock());
const getAgentSettings = vi.fn();
vi.mock('@/lib/frappe-sdk', async (orig) => ({
  ...(await orig<Record<string, unknown>>()),
  call: { get: (...a: unknown[]) => getAgentSettings(...a) },
}));

import { resetParallelEnabled } from '@/lib/flow-graph/useParallelEnabled';
import { LoopForm } from '../LoopForm';
import { latest, renderForm } from './formTestKit';

globalThis.ResizeObserver ??= class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver;
Element.prototype.scrollIntoView ??= () => {};
afterEach(() => {
  cleanup();
  resetParallelEnabled();
  getAgentSettings.mockReset();
});

describe('LoopForm mode toggle', () => {
  it('is hidden while the parallel switch is off', async () => {
    getAgentSettings.mockResolvedValue({ message: { enabled: false } });
    renderForm(LoopForm, { type: 'foreach' });
    await screen.findByTestId('flow-hint-loop-items');
    expect(screen.queryByTestId('flow-loop-mode-group')).toBeNull();
  });

  it('is hidden when the switch cannot be read', async () => {
    getAgentSettings.mockRejectedValue(new Error('denied'));
    renderForm(LoopForm, { type: 'foreach' });
    await screen.findByTestId('flow-hint-loop-items');
    expect(screen.queryByTestId('flow-loop-mode-group')).toBeNull();
  });

  it('switches to parallel with a concurrency box and back to sequential', async () => {
    getAgentSettings.mockResolvedValue({ message: { enabled: true } });
    renderForm(LoopForm, { type: 'foreach' });
    const par = await screen.findByTestId('flow-loop-mode-parallel');
    expect(screen.getByTestId('flow-loop-mode-sequential').getAttribute('aria-checked')).toBe('true');
    fireEvent.click(par);
    await waitFor(() => expect(latest.mode).toBe('parallel'));
    fireEvent.change(await screen.findByTestId('flow-field-test-max_concurrency'), { target: { value: '3' } });
    await waitFor(() => expect(latest.max_concurrency).toBe(3));
    fireEvent.click(screen.getByTestId('flow-loop-mode-sequential'));
    await waitFor(() => expect(latest.mode).toBeUndefined());
    expect(latest.max_concurrency).toBeUndefined();
  });

  it('keeps showing the choice for a loop that is already parallel', async () => {
    getAgentSettings.mockResolvedValue({ message: { enabled: false } });
    renderForm(LoopForm, { type: 'foreach', mode: 'parallel' });
    expect((await screen.findByTestId('flow-loop-mode-parallel')).getAttribute('aria-checked')).toBe('true');
  });
});
