import type { DecisionDeployment, DecisionModel } from '@/services/decision/decisionApi';
import { healthOf, isUsableDeployment } from '@/components/decision/policy/deploymentRow';

type PickerDeployment = Pick<
  DecisionDeployment,
  'name' | 'deployment_name' | 'provider' | 'provider_model_id' | 'enabled' | 'health_status' | 'priority'
>;

/** Plain-language reason a deployment is not offered as a normal option. */
export function unusableReason(d: Pick<DecisionDeployment, 'enabled' | 'health_status'>): string {
  if (!d.enabled) return 'Disabled';
  if (healthOf(d as DecisionDeployment) === 'unhealthy') return 'Failing its connection test';
  return '';
}

/** Split a deployment list into pickable options and a muted group with reasons. */
export function splitDeployments<T extends PickerDeployment>(deps: T[]) {
  const usable: T[] = [];
  const unusable: Array<T & { reason: string }> = [];
  for (const d of deps) {
    if (isUsableDeployment(d)) usable.push(d);
    else unusable.push({ ...d, reason: unusableReason(d) });
  }
  return { usable, unusable };
}

/**
 * Human label for each deployment. Blank names fall back to the provider or id; names that
 * still collide get the provider, then the provider model id, then a priority suffix.
 */
export function deploymentLabels<T extends PickerDeployment>(deps: T[]): Record<string, string> {
  const base = (d: T) => (d.deployment_name || '').trim() || d.provider || d.name;
  const counts = new Map<string, number>();
  deps.forEach((d) => counts.set(base(d), (counts.get(base(d)) || 0) + 1));
  const stage1: Record<string, string> = {};
  deps.forEach((d) => {
    const b = base(d);
    const dup = (counts.get(b) || 0) > 1;
    stage1[d.name] = dup && d.provider && !b.includes(d.provider) ? `${b} (${d.provider})` : b;
  });
  const seen = new Map<string, number>();
  Object.values(stage1).forEach((l) => seen.set(l, (seen.get(l) || 0) + 1));
  const out: Record<string, string> = {};
  deps.forEach((d) => {
    let label = stage1[d.name];
    if ((seen.get(label) || 0) > 1) {
      label = d.provider_model_id ? `${label} · ${d.provider_model_id}` : label;
      if ((seen.get(stage1[d.name]) || 0) > 1 && !d.provider_model_id) label = `${label} · priority ${d.priority ?? 0}`;
    }
    out[d.name] = label;
  });
  return out;
}

/**
 * The single deployment that is effectively the default for one model: the flagged one that is
 * usable (lowest priority number wins a tie). Disabled or failing deployments never qualify.
 */
export function effectiveDefaultName<T extends PickerDeployment & { is_default_for_model?: number }>(
  deps: T[],
): string | null {
  const flagged = deps
    .filter((d) => d.is_default_for_model && isUsableDeployment(d))
    .sort((a, b) => (a.priority ?? 0) - (b.priority ?? 0));
  return flagged[0]?.name ?? null;
}

/** Label for a decision model that is never blank. */
export function modelLabel(m: Pick<DecisionModel, 'name' | 'display_name' | 'model_name'>): string {
  return (m.display_name || '').trim() || (m.model_name || '').trim() || m.name;
}

type PickerModel = Pick<DecisionModel, 'name' | 'enabled'> & { deployments?: DecisionModel['deployments'] };

/**
 * A model is offered as a normal option when it is on and, where its deployments are known
 * (admins get them), at least one deployment is usable. Callers without deployment detail
 * only ever receive enabled models, so `enabled` alone decides for them.
 */
export function isUsableModel(m: PickerModel): boolean {
  if (!m.enabled) return false;
  return m.deployments === undefined || m.deployments.some(isUsableDeployment);
}

/** Usable-first rule for every model picker: pickable models, then a muted group that says why. */
export function splitModels<T extends PickerModel>(models: T[]) {
  const usable: T[] = [];
  const unusable: Array<T & { reason: string }> = [];
  for (const m of models) {
    if (isUsableModel(m)) usable.push(m);
    else unusable.push({ ...m, reason: m.enabled ? 'No working deployment' : 'Disabled' });
  }
  return { usable, unusable };
}

/** First usable model. Never a disabled one: a picker with none selected beats a default that cannot run. */
export function firstUsableModel<T extends PickerModel>(models: T[]): T | undefined {
  return models.find(isUsableModel);
}

const PROBE_MESSAGES: Record<string, string> = {
  DEPLOYMENT_UNAVAILABLE: 'Huf could not reach the model.',
  DECISION_PROVIDER_UNAVAILABLE: 'The provider could not be reached or refused the request.',
  TIMEOUT: 'The model did not answer in time.',
  DECISION_TIMEOUT: 'The model did not answer in time.',
  PROVIDER_AUTH: 'The provider rejected the API key.',
  BACKEND_NOT_REGISTERED: 'The decision method chosen for this model is not installed on this site.',
  DECISION_POLICY_INVALID: 'The test question was rejected as invalid.',
  INTERNAL_ERROR: 'The test could not finish.',
};
const PROBE_NEXT: Record<string, string> = {
  PROVIDER_AUTH: 'Check the API key in the provider, then test again.',
  TIMEOUT: 'Try again, or check the web address.',
  DECISION_TIMEOUT: 'Try again, or check the web address.',
  BACKEND_NOT_REGISTERED: 'Pick another decision method in Configure.',
};

/** Toast copy for a failed connection test: plain message, next step, raw code kept as details. */
export function describeProbeFailure(code: string | null | undefined) {
  const key = (code || '').toUpperCase();
  return {
    title: PROBE_MESSAGES[key] || 'The connection test failed.',
    next: PROBE_NEXT[key] || 'Check the web address, endpoint path and API key in Configure, then test again.',
    technical: code ? `Technical details: ${code}` : 'Technical details: no error code returned',
  };
}

/** Names of the one effective default deployment per decision model across a flat row list. */
export function effectiveDefaultNames<
  T extends PickerDeployment & { is_default_for_model?: number; decision_model_name: string; decision_model?: string },
>(rows: T[]): Set<string> {
  // The scope of "default" is one decision model. Group by its id, not its display name: two
  // models can share a label, and each still owns exactly one default.
  const byModel = new Map<string, T[]>();
  rows.forEach((r) => {
    const key = r.decision_model || r.decision_model_name;
    byModel.set(key, [...(byModel.get(key) || []), r]);
  });
  const out = new Set<string>();
  byModel.forEach((g) => {
    const n = effectiveDefaultName(g);
    if (n) out.add(n);
  });
  return out;
}

/** "Start from a template" lists each title once and skips untitled rows. Test data is kept out at the source, not by name. */
export function relevantTemplates<T extends { policy_name?: string }>(rows: T[]): T[] {
  const seen = new Set<string>();
  return rows.filter((r) => {
    const label = (r.policy_name || '').trim();
    if (!label || seen.has(label.toLowerCase())) return false;
    seen.add(label.toLowerCase());
    return true;
  });
}
