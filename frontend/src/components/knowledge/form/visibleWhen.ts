import type { AdvancedConfigSchemaEntry } from '@/services/knowledgeApi';

/**
 * `visible_when` keys may name another advanced-config field (e.g. `faiss_index_type`)
 * or a first-class form field (e.g. `knowledge_type`). Advanced config wins, then root.
 */
export function isEntryVisible(
  entry: Pick<AdvancedConfigSchemaEntry, 'visible_when'>,
  values: Record<string, unknown>,
): boolean {
  if (!entry.visible_when) return true;
  const advanced = (values.advanced_config ?? {}) as Record<string, unknown>;
  return Object.entries(entry.visible_when).every(([field, expected]) => {
    const actual = field in advanced ? advanced[field] : values[field];
    return actual === expected;
  });
}
