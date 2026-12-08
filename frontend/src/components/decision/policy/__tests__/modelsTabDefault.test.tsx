// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { defaultDeploymentLabel, ModelsTab } from '../ModelsTab';
import { effectiveDefaultNames } from '../deploymentPickers';

afterEach(cleanup);

const dep = (name: string, extra: Record<string, unknown> = {}) => ({
  name, deployment_name: name, provider: 'p', provider_model_id: 'm', enabled: 1, health_status: 'healthy', priority: 0, ...extra,
});

describe('Models catalogue default', () => {
  it('names the default deployment on the model, with no badge on the catalogue itself', () => {
    const models = [{ name: 'm1', model_name: 'M1', model_key: 'm1', enabled: 1, deployments: [dep('d1'), dep('d2')], default_deployment: 'd2' }];
    render(<ModelsTab models={models as never} loading={false} canAdmin busy={null} onToggle={vi.fn()} onAdd={vi.fn()} />);
    expect(screen.getByText(/Default: d2/)).toBeTruthy();
    expect(screen.queryByText('Default')).toBeNull();
  });

  it('says nothing when the model has no usable default', () => {
    expect(defaultDeploymentLabel({ default_deployment: null, deployments: [] })).toBe('');
  });

  it('keeps one default per model however many deployments load', () => {
    const rows = Array.from({ length: 30 }, (_, i) => ({
      ...dep(`d${i}`, { is_default_for_model: 1, priority: i }),
      decision_model: i < 15 ? 'm1' : 'm2', decision_model_name: i < 15 ? 'M1' : 'M2',
    }));
    const names = effectiveDefaultNames(rows as never);
    expect([...names].sort()).toEqual(['d0', 'd15']);
  });
});
