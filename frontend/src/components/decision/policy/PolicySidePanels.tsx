import { Badge } from '@/components/ui/badge';
import { formatTimeAgo } from '@/utils/time';
import { FALLBACK_ACTIONS, type PolicyDefinition } from '@/components/decision/QuestionBuilder';
import type { PolicyVersionRow } from '@/components/decision/policy/policyEditorTypes';

/** Side column of the policy editor: a short preview of the definition and its version history. */
export function PolicySidePanels({
  definition,
  versions,
}: {
  definition: PolicyDefinition;
  versions: PolicyVersionRow[];
}) {
  return (
    <aside className="min-w-0 self-start xl:sticky xl:top-16 space-y-4">
          <div className="rounded-lg border border-line bg-panel p-4 space-y-2">
            <h3 className="font-mono text-eyebrow uppercase text-steel">Preview</h3>
            <p className="text-sm text-ink">
              {definition.questions.length} question{definition.questions.length === 1 ? '' : 's'}
            </p>
            {definition.questions.length > 0 && (
              <ul className="text-xs text-steel space-y-1">
                {definition.questions.map((q, i) => (
                  <li key={i} className="truncate">
                    <span className="font-mono">{q.kind}</span> — {q.id || `question ${i + 1}`}
                  </li>
                ))}
              </ul>
            )}
            <div className="pt-2 border-t border-line text-xs text-steel space-y-1">
              <div>
                If the model fails:{' '}
                <span className="text-ink">
                  {FALLBACK_ACTIONS.find((a) => a.value === definition.fallback_action)?.label ||
                    definition.fallback_action ||
                    'Not set'}
                </span>
              </div>
              <div>
                Minimum confidence:{' '}
                <span className="text-ink">{definition.minimum_confidence ?? 'Off'}</span>
              </div>
            </div>
          </div>

          <div className="rounded-lg border border-line bg-panel p-4 space-y-2">
            <h3 className="font-mono text-eyebrow uppercase text-steel">Versions</h3>
            {versions.length === 0 ? (
              <p className="text-xs text-steel">
                Not published yet. Save a draft, then Publish to create v1.
              </p>
            ) : (
              <ul className="text-xs space-y-1.5">
                {versions.map((v) => (
                  <li key={v.name} className="flex items-center justify-between gap-2">
                    <span className="font-mono text-ink">v{v.version_number}</span>
                    <Badge variant={v.status === 'Published' ? 'success' : v.status === 'Retired' ? 'secondary' : 'outline'} size="sm">
                      {v.status}
                    </Badge>
                    <span className="text-steel-soft truncate">
                      {v.published_at ? formatTimeAgo(v.published_at) : '—'}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
    </aside>
  );
}
