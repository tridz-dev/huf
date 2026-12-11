import { formatSiteTime } from '@/lib/serverTime';
const STATUS_LABELS: Record<string, string> = {
  success: 'Answered',
  answered: 'Answered',
  failed: 'Failed',
  error: 'Failed',
  fallback: 'Fell back',
  unsupported: 'Not supported',
};

export function callStatusLabel(status: unknown): string {
  const key = String(status ?? '').toLowerCase();
  return STATUS_LABELS[key] ?? (key ? key.charAt(0).toUpperCase() + key.slice(1) : 'Unknown');
}

const isFailed = (row: Record<string, unknown>) => !['success', 'answered'].includes(String(row.status).toLowerCase());

/** Answered calls first, then failed ones, each group keeping the server's newest-first order. */
export function orderCalls<T extends Record<string, unknown>>(rows: T[]): T[] {
  return [...rows].sort((a, b) => Number(isFailed(a)) - Number(isFailed(b)));
}

/** Human label for a recorded call: when it ran, how it ended, how sure the model was (only if it said so) and which model. */
export function callLabel(row: Record<string, unknown>, index = 0): string {
  const when = formatSiteTime(row.started_at as string | null | undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
  const parts = [when || `Call ${index + 1}`];
  parts.push(callStatusLabel(row.status));
  if (!isFailed(row) && typeof row.confidence === 'number') {
    parts.push(`${Math.round(row.confidence * 100)}% confident`);
  }
  const model = row.resolved_model || row.decision_model;
  if (model) parts.push(String(model));
  return parts.join(' · ');
}

/** Turn the server's replay error into advice a policy author can act on. */
export function replayErrorMessage(message: string): string {
  if (/store_state|state_snapshot/i.test(message)) {
    return 'This call cannot be replayed because its policy did not keep the state it ran on. Turn on "Store state" in the policy, run it again, then replay the new call.';
  }
  return message || 'The replay did not run. Try again.';
}

/** Plain-language versions of the server's replay caveats; unknown ones are dropped. */
export function plainLimitations(limitations: string[] | undefined): string[] {
  const out: string[] = [];
  for (const l of limitations ?? []) {
    if (l.startsWith('state:')) out.push('Ran on the state stored with the original call.');
    else if (l.startsWith('candidates: reconstructed'))
      out.push('The options were rebuilt from the original call, without their descriptions.');
    else if (l.startsWith('candidates: caller-supplied')) out.push('Ran with options you supplied.');
  }
  return out;
}
