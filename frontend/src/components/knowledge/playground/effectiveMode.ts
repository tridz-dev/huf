import type { SearchMode } from '@/services/knowledge/insightsApi';

/**
 * The mode the control should show as selected. A picked mode only counts when the source can run it;
 * otherwise the mode the backend applied, otherwise the only supported one. Null only when nothing is known.
 */
export function effectiveMode(picked: SearchMode | null, applied: SearchMode | null, supported: SearchMode[] | null | undefined): SearchMode | null {
  const ok = (m: SearchMode | null): m is SearchMode => !!m && (!supported?.length || supported.includes(m));
  if (ok(picked)) return picked;
  if (ok(applied)) return applied;
  return supported?.length === 1 ? supported[0] : null;
}
