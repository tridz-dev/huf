import type { AdvancedConfigSchemaEntry } from '@/services/knowledgeApi';

/** The entry's plain-language message when a typed value breaks its declared pattern; nothing while empty. */
export function patternError(entry: Pick<AdvancedConfigSchemaEntry, 'pattern' | 'pattern_message'>, value: unknown): string | null {
  const text = typeof value === 'string' ? value : '';
  if (!entry.pattern || text === '') return null;
  try {
    return new RegExp(entry.pattern).test(text) ? null : (entry.pattern_message ?? 'This value is not valid.');
  } catch {
    return null;
  }
}

export function PatternError({ error }: { error: string | null }) {
  if (!error) return null;
  return (
    <p role="alert" className="text-sm font-medium text-destructive">
      {error}
    </p>
  );
}
