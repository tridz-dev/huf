// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import {
  deploymentLabels,
  describeProbeFailure,
  effectiveDefaultName,
  effectiveDefaultNames,
  firstUsableModel,
  modelLabel,
  relevantTemplates,
  splitModels,
  splitDeployments,
} from '../deploymentPickers';
import { ProbeFailureDetails } from '../ProbeFailureDetails';

const dep = (o: Record<string, unknown>) =>
  ({ name: 'd', deployment_name: '', provider: 'p', provider_model_id: 'm', enabled: 1, health_status: '', priority: 0, ...o }) as never;

describe('deployment pickers', () => {
  it('splits usable from disabled/unhealthy with reasons', () => {
    const { usable, unusable } = splitDeployments([
      dep({ name: 'a' }),
      dep({ name: 'b', enabled: 0 }),
      dep({ name: 'c', health_status: 'failed' }),
      dep({ name: 'd', health_status: 'healthy' }),
    ]);
    expect(usable.map((d: { name: string }) => d.name)).toEqual(['a', 'd']);
    expect(unusable.map((d: { reason: string }) => d.reason)).toEqual(['Disabled', 'Failing its connection test']);
  });

  it('disambiguates duplicate names and fills blanks', () => {
    const labels = deploymentLabels([
      dep({ name: 'a', deployment_name: 'Jev 1.13', provider: 'Acme' }),
      dep({ name: 'b', deployment_name: 'Jev 1.13', provider: 'Zed' }),
      dep({ name: 'c', deployment_name: '', provider: 'Zed' }),
    ]);
    expect(labels).toEqual({ a: 'Jev 1.13 (Acme)', b: 'Jev 1.13 (Zed)', c: 'Zed' });
  });

  it('names exactly one usable default', () => {
    const deps = [
      dep({ name: 'a', is_default_for_model: 1, enabled: 0 }),
      dep({ name: 'b', is_default_for_model: 1, priority: 2 }),
      dep({ name: 'c', is_default_for_model: 1, priority: 1 }),
    ];
    expect(effectiveDefaultName(deps)).toBe('c');
    expect(effectiveDefaultName([deps[0]])).toBeNull();
  });

  it('gives each decision model exactly one default badge even when models share a label', () => {
    const rows = [
      dep({ name: 'a1', is_default_for_model: 1, decision_model: 'm1', decision_model_name: 'Same label' }),
      dep({ name: 'a2', is_default_for_model: 1, decision_model: 'm1', decision_model_name: 'Same label', priority: 5 }),
      dep({ name: 'b1', is_default_for_model: 1, decision_model: 'm2', decision_model_name: 'Same label' }),
    ];
    expect([...effectiveDefaultNames(rows)].sort()).toEqual(['a1', 'b1']);
  });

  it('puts disabled models and models without a working deployment in the muted group', () => {
    const models = [
      { name: 'off', enabled: 0 },
      { name: 'down', enabled: 1, deployments: [dep({ enabled: 0 })] },
      { name: 'ok', enabled: 1, deployments: [dep({})] },
      { name: 'plain', enabled: 1 },
    ] as never[];
    const { usable, unusable } = splitModels(models);
    expect(usable.map((m: { name: string }) => m.name)).toEqual(['ok', 'plain']);
    expect(unusable.map((m: { reason: string }) => m.reason)).toEqual(['Disabled', 'No working deployment']);
    expect((firstUsableModel(models) as { name: string } | undefined)?.name).toBe('ok');
    expect(firstUsableModel([models[0]])).toBeUndefined();
  });

  it('lists each template title once and does not filter by name pattern', () => {
    const rows = [{ policy_name: 'Test queue' }, { policy_name: 'test queue' }, { policy_name: ' ' }, { policy_name: 'Refunds' }];
    expect(relevantTemplates(rows).map((r) => r.policy_name)).toEqual(['Test queue', 'Refunds']);
  });

  it('never returns a blank model label', () => {
    expect(modelLabel({ name: 'x', display_name: ' ', model_name: '' } as never)).toBe('x');
  });

  it('keeps the raw code out of the headline and inside details', () => {
    const d = describeProbeFailure('PROVIDER_AUTH');
    expect(d.title).not.toContain('PROVIDER_AUTH');
    render(<ProbeFailureDetails code="PROVIDER_AUTH" />);
    expect(screen.getByText('Technical details')).toBeTruthy();
    expect(screen.getByText('PROVIDER_AUTH')).toBeTruthy();
  });
});
