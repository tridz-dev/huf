import type { DecisionDeployment } from '@/services/decision/decisionApi';

/** One card per deployment, carrying the Decision Model it serves. */
export interface DeploymentRow extends DecisionDeployment {
  decision_model_name: string;
  /** Id of the Decision Model; the scope within which exactly one deployment is the default. */
  decision_model?: string;
}

export type Health = 'healthy' | 'unhealthy' | 'unknown';

/** A deployment may be offered in a picker or shown as the default only when it is on and not known to be down. */
export function isUsableDeployment(d: Pick<DecisionDeployment, 'enabled' | 'health_status'>): boolean {
  return Boolean(d.enabled) && healthOf(d as DecisionDeployment) !== 'unhealthy';
}

export function healthOf(d: DecisionDeployment): Health {
  if (d.health_status === 'healthy' || d.health_status === 'ok') return 'healthy';
  if (d.health_status) return 'unhealthy';
  return 'unknown';
}

