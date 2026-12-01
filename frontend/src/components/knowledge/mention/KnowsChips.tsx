import { Hash } from 'lucide-react';
import type { KnownSource } from './useAgentKnows';

interface Props { sources: KnownSource[]; max?: number; onPick?: (name: string) => void }

/** "Knows: # A  # B  +2 more": what the agent can answer from, shown before the user asks (mockup c14). */
export function KnowsChips({ sources, max = 3, onPick }: Props) {
  if (sources.length === 0) return null;
  const shown = sources.slice(0, max);
  const more = sources.length - shown.length;
  return (
    <div data-testid="knows-chips" className="flex flex-wrap items-center gap-1.5 text-[12px] text-steel">
      <span>Knows:</span>
      {shown.map((s) => (
        <button key={s.name} type="button" disabled={!onPick} onClick={() => onPick?.(s.name)} title={s.via ? `Via skill ${s.via}` : undefined}
          className="inline-flex max-w-[14rem] items-center gap-1 rounded-full bg-signal/10 px-2.5 py-0.5 text-signal-ink enabled:hover:bg-signal/15">
          <Hash aria-hidden="true" className="h-3 w-3 shrink-0" />
          <span className="truncate">{s.name}</span>
        </button>
      ))}
      {more > 0 && <span>+{more} more</span>}
    </div>
  );
}
