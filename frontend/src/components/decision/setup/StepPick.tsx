import { useMemo, useState } from 'react';
import { Cpu, Search, Wrench } from 'lucide-react';
import { Input } from '@/components/ui/input';
import { cn } from '@/lib/utils';
import type { SetupBackend, SetupEntry } from '@/services/decision/decisionSetupApi';
import { searchEntries } from './setupState';

interface StepPickProps {
  entries: SetupEntry[];
  backends: SetupBackend[];
  selectedKey: string;
  onPickEntry: (entry: SetupEntry) => void;
  onPickBackend: (backend: SetupBackend) => void;
}

function Option({ selected, onClick, title, detail, tag, note }: { selected: boolean; onClick: () => void; title: string; detail: string; tag?: string; note?: string }) {
  return (
    <div role="presentation">
      <button
        type="button"
        role="radio"
        aria-checked={selected}
        onClick={onClick}
        className={cn(
          'flex w-full flex-col gap-1 rounded border px-3 py-2.5 text-left transition-colors',
          'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
          selected ? 'border-ink bg-paper-soft' : 'border-line hover:bg-paper-soft'
        )}
      >
        <span className="flex items-center justify-between gap-2">
          <span className="min-w-0 truncate text-ui-text text-ink">{title}</span>
          {tag && <span className="shrink-0 rounded-full border border-line px-2 text-micro text-steel">{tag}</span>}
        </span>
        <span className="text-micro text-steel">{detail}</span>
        {note && <span className="text-micro text-steel">Unverified note: {note}</span>}
      </button>
    </div>
  );
}

/** Same label on several entries: add the model id so people can tell them apart. */
export function entryTitles(entries: SetupEntry[]): Map<string, string> {
  const counts = new Map<string, number>();
  for (const e of entries) counts.set(e.label, (counts.get(e.label) ?? 0) + 1);
  return new Map(entries.map((e) => [e.key, (counts.get(e.label) ?? 0) > 1 && e.provider_model_id ? `${e.label} (${e.provider_model_id})` : e.label]));
}

function entryTag(e: SetupEntry): string | undefined {
  if (e.enabled === false) return 'Not enabled';
  return SOURCE_TAG[e.source];
}

function genericDetail(e: SetupEntry): string {
  if (e.key.startsWith('litellm/')) {
    return e.wire_protocol === 'litellm_proxy_decisions'
      ? 'Your LiteLLM proxy, sending OpenAI-style decisions requests'
      : 'Your LiteLLM proxy, sending System One requests';
  }
  return e.wire_protocol === 'openai_decisions' ? 'For OpenAI-style /v1/decisions endpoints' : 'For System One endpoints';
}

const SOURCE_TAG: Record<SetupEntry['source'], string | undefined> = { builtin: undefined, hook: 'From an app', seed: 'Sample' };

/** Step 1: choose a catalog model, a custom endpoint, or a decision method that needs no provider. */
export function StepPick({ entries, backends, selectedKey, onPickEntry, onPickBackend }: StepPickProps) {
  const [query, setQuery] = useState('');
  const visible = useMemo(() => searchEntries(entries, query), [entries, query]);
  const generic = visible.filter((e) => e.key.startsWith('custom/') || e.key.startsWith('litellm/'));
  const listed = visible.filter((e) => !generic.includes(e));
  const titles = useMemo(() => entryTitles(entries), [entries]);
  const local = backends.filter((b) => b.local && b.adapter_id !== 'fake');

  return (
    <div className="space-y-6">
      <div className="relative max-w-md">
        <Search aria-hidden="true" className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-steel-soft" />
        <Input
          aria-label="Search models"
          placeholder="Search models"
          className="pl-9"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
      </div>

      {listed.length > 0 && (
        <section aria-labelledby="pick-listed" className="space-y-2">
          <h2 id="pick-listed" className="flex items-center gap-2 text-ui-text text-ink">
            <Cpu aria-hidden="true" className="h-4 w-4 text-steel" /> Models Huf knows about
          </h2>
          <div role="radiogroup" aria-labelledby="pick-listed" className="grid gap-2 sm:grid-cols-2">
            {listed.map((e) => (
              <Option
                key={e.key}
                selected={selectedKey === e.key}
                onClick={() => onPickEntry(e)}
                title={titles.get(e.key) ?? e.label}
                detail={`${e.vendor}${e.provider_ready ? ' · key saved' : ''}`}
                tag={entryTag(e)}
                note={e.notes || undefined}
              />
            ))}
          </div>
        </section>
      )}

      {generic.length > 0 && (
        <section aria-labelledby="pick-custom" className="space-y-2">
          <h2 id="pick-custom" className="text-ui-text text-ink">Any other model</h2>
          <p className="text-micro text-steel">
            Not listed? Point Huf at any endpoint that speaks one of the supported protocols. You will enter the web address and model id, and a key if the endpoint uses one.
          </p>
          <div role="radiogroup" aria-labelledby="pick-custom" className="grid gap-2 sm:grid-cols-2">
            {generic.map((e) => (
              <Option
                key={e.key}
                selected={selectedKey === e.key}
                onClick={() => onPickEntry(e)}
                title={e.label}
                detail={genericDetail(e)}
                note={e.notes || undefined}
              />
            ))}
          </div>
        </section>
      )}

      {local.length > 0 && !query && (
        <section aria-labelledby="pick-local" className="space-y-2">
          <h2 id="pick-local" className="flex items-center gap-2 text-ui-text text-ink">
            <Wrench aria-hidden="true" className="h-4 w-4 text-steel" /> Decision methods that run inside Huf
          </h2>
          <p className="text-micro text-steel">No provider, key or web address needed.</p>
          <div role="radiogroup" aria-labelledby="pick-local" className="grid gap-2 sm:grid-cols-2">
            {local.map((b) => (
              <Option
                key={b.adapter_id}
                selected={selectedKey === `backend:${b.adapter_id}`}
                onClick={() => onPickBackend(b)}
                title={b.label}
                detail="Runs on this site"
                tag={b.source === 'hook' ? 'From an app' : undefined}
              />
            ))}
          </div>
        </section>
      )}

      {visible.length === 0 && <p className="text-ui-text text-steel">No model matches "{query}". Clear the search to see every option.</p>}
    </div>
  );
}
