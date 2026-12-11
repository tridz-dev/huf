// @vitest-environment jsdom
import { cleanup, fireEvent, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('@/contexts/FlowContext', async () => (await import('./formTestKit')).contextMock());
vi.mock('@/hooks/flow/useFlowPermissions', async () => (await import('./formTestKit')).permissionsMock());
vi.mock('@/services/flow/catalogApi', async () => (await import('./formTestKit')).catalogMock());

import { ParallelForm } from '../steps/ParallelForm';
import { flow, latest, renderForm } from './formTestKit';

globalThis.ResizeObserver ??= class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver;
Element.prototype.scrollIntoView ??= () => {};
afterEach(() => {
  cleanup();
  flow.edges.length = 0;
});

const body = (id: string, target: string) => ({ id, source: 'step', target, sourceHandle: 'body', data: { route: 'body' } });

describe('ParallelForm', () => {
  it('counts the paths and asks for a second one', async () => {
    flow.edges.push(body('b1', 'end'));
    renderForm(ParallelForm, { type: 'parallel' });
    expect((await screen.findByTestId('flow-parallel-count')).textContent).toBe('1 path');
    expect(screen.getByTestId('flow-parallel-error-branches').textContent).toContain('at least two');
  });

  it('shows no error for two paths and hides the first-N box until chosen', async () => {
    flow.edges.push(body('b1', 'end'), body('b2', 'other'));
    renderForm(ParallelForm, { type: 'parallel', join: 'all' });
    expect((await screen.findByTestId('flow-parallel-count')).textContent).toBe('2 paths');
    expect(screen.queryByTestId('flow-parallel-error-branches')).toBeNull();
    expect(screen.queryByTestId('flow-field-test-first_n')).toBeNull();
  });

  it('flags a first-N larger than the paths and stores a typed concurrency', async () => {
    flow.edges.push(body('b1', 'end'), body('b2', 'other'));
    renderForm(ParallelForm, { type: 'parallel', join: 'first_n', first_n: 5 });
    expect((await screen.findByTestId('flow-parallel-error-first_n')).textContent).toContain('1 to 2');
    fireEvent.change(screen.getByTestId('flow-field-test-max_concurrency'), { target: { value: '3' } });
    expect(latest.max_concurrency).toBe(3);
    fireEvent.change(screen.getByTestId('flow-field-test-max_concurrency'), { target: { value: '' } });
    expect(latest.max_concurrency).toBeUndefined();
  });

  it('labels max_concurrency as reserved and says paths run in order', async () => {
    flow.edges.push(body('b1', 'end'), body('b2', 'other'));
    renderForm(ParallelForm, { type: 'parallel' });
    expect((await screen.findByTestId('flow-hint-parallel-max')).textContent).toContain('no effect');
    expect(screen.getByText(/reserved, no effect today/i)).toBeTruthy();
    expect(screen.getAllByText(/one after another, in order/i).length).toBeGreaterThan(0);
  });
});
