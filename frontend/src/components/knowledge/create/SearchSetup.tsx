import { useFormContext } from 'react-hook-form';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { knowledgeTypes } from '@/data/knowledge';
import { cn } from '@/lib/utils';
import type { KnowledgeSourceFormValues } from '../types';
import { BackendConnectionFields } from './CreateSourceAdvanced';
import { ConnectionTest } from './ConnectionTest';
import { EmbeddingModelPicker } from './EmbeddingModelPicker';
import { nextRadioIndex } from './radioKeys';
import { EXTERNAL_BACKENDS, searchModeOf, type SearchMode } from './createSourceHelpers';

const SMART_DEFAULT_TYPE = 'zvec';
const EXTERNAL_DEFAULT_TYPE = 'chroma';

const MODES: Array<{ key: SearchMode; label: string; hint: string; badge?: string }> = [
  { key: 'keyword', label: 'Keyword', hint: 'Matches the words people type. Works instantly with no setup.' },
  { key: 'smart', label: 'Smart', badge: 'Recommended', hint: 'Smart search understands questions and meaning, not just matching words.' },
  { key: 'external', label: 'External database', hint: 'Store the search index in a vector database you already run.' },
];

const BACKEND_OPTIONS = knowledgeTypes.filter((t) => (EXTERNAL_BACKENDS as readonly string[]).includes(t.value));

/** One choice instead of three controls: Keyword, Smart or External database. Only the chosen panel shows. */
export function SearchSetup() {
  const form = useFormContext<KnowledgeSourceFormValues>();
  const type = form.watch('knowledge_type');
  const mode = searchModeOf(type);

  const choose = (next: SearchMode) => {
    if (next === mode) return;
    const target = next === 'keyword' ? 'sqlite_fts' : next === 'smart' ? SMART_DEFAULT_TYPE : EXTERNAL_DEFAULT_TYPE;
    form.setValue('knowledge_type', target, { shouldValidate: true, shouldDirty: true });
  };

  return (
    <div className="space-y-3">
      <Label id="search-mode-label">How should we search?</Label>
      <div role="radiogroup" aria-labelledby="search-mode-label" className="flex gap-1 rounded-[10px] border border-border bg-paper-deep p-[3px]"
        onKeyDown={(e) => {
          const radios = Array.from(e.currentTarget.querySelectorAll<HTMLButtonElement>('[role="radio"]'));
          const at = radios.indexOf(document.activeElement as HTMLButtonElement);
          const to = at < 0 ? null : nextRadioIndex(e.key, at, radios.length);
          if (to === null) return;
          e.preventDefault();
          radios[to].focus();
          choose(MODES[to].key);
        }}
      >
        {MODES.map((m) => (
          <button
            key={m.key}
            type="button"
            role="radio"
            aria-checked={mode === m.key}
            tabIndex={mode === m.key ? 0 : -1}
            data-testid={`search-mode-${m.key}`}
            onClick={() => choose(m.key)}
            className={cn(
              'flex-1 rounded-lg px-2 py-2 text-sm transition-colors',
              mode === m.key ? 'bg-card font-semibold text-ink shadow-sm ring-1 ring-border' : 'font-medium text-steel hover:text-ink',
            )}
          >
            {m.label}
            {m.badge && <em className="ml-1.5 rounded-full bg-signal/10 px-1.5 py-px text-meta font-semibold not-italic text-signal-ink">{m.badge}</em>}
          </button>
        ))}
      </div>
      <p className="text-xs text-steel">{MODES.find((m) => m.key === mode)?.hint}</p>
      {mode === 'smart' && <EmbeddingModelPicker />}
      {mode === 'external' && (
        <div className="space-y-4 rounded-xl border border-border bg-card p-4" data-testid="external-panel">
          <div className="space-y-1.5">
            <Label htmlFor="external-backend">Backend</Label>
            <Select value={type} onValueChange={(v) => form.setValue('knowledge_type', v as KnowledgeSourceFormValues['knowledge_type'], { shouldValidate: true })}>
              <SelectTrigger id="external-backend" data-testid="external-backend">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {BACKEND_OPTIONS.map((o) => (
                  <SelectItem key={o.value} value={o.value}>
                    {o.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <BackendConnectionFields />
          <EmbeddingModelPicker />
          <ConnectionTest />
        </div>
      )}
    </div>
  );
}
