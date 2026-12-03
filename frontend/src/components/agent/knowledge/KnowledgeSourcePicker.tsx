import { Badge } from '@/components/ui/badge';
import { documentCountLabel } from '@/lib/knowledge/documentCount';
import { Command, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from '@/components/ui/command';
import { cn } from '@/lib/utils';
import type { AttachableSource } from './useAttachableSources';
import { HEALTH_BADGE, HEALTH_HINT, HEALTH_LABEL, isAttachable, searchMethodLabel } from './sourceHealth';

interface Props {
  sources: AttachableSource[];
  value: string;
  onChange: (name: string) => void;
  loading?: boolean;
  /** Sources that cannot be picked, with the reason (e.g. already linked to this agent). */
  disabledReasons?: Record<string, string>;
}

/** Ready sources first and selectable; broken ones listed last, disabled, each with its reason (mockup c09). */
export function KnowledgeSourcePicker({ sources, value, onChange, loading, disabledReasons = {} }: Props) {
  const usable = sources
    .filter((s) => !disabledReasons[s.name] && (isAttachable(s.health) || s.name === value))
    .sort((a, b) => Number(b.health === 'ready') - Number(a.health === 'ready'));
  const blocked = sources.filter((s) => !usable.includes(s));
  const row = (s: AttachableSource, ok: boolean) => {
    const selected = value === s.name;
    return (
      <CommandItem
        key={s.name}
        value={`${s.label} ${s.name}`}
        disabled={!ok}
        onSelect={() => ok && onChange(s.name)}
        className={cn('flex items-start gap-3', !ok && 'opacity-60', selected && 'bg-signal/5')}
      >
        <span aria-hidden="true" className={cn('mt-1 h-4 w-4 shrink-0 rounded-full border-[1.5px]', selected ? 'border-signal bg-signal shadow-[inset_0_0_0_3px_hsl(var(--panel,0_0%_100%))]' : 'border-line')} />
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <span className="truncate text-sm font-medium">{s.label}</span>
            <Badge variant={disabledReasons[s.name] ? 'pill-neutral' : HEALTH_BADGE[s.health]} className="shrink-0">{disabledReasons[s.name] ? 'Added' : HEALTH_LABEL[s.health]}</Badge>
          </div>
          {ok ? (
            <p className="text-xs text-steel">{documentCountLabel(s.counts)} · {searchMethodLabel(s.knowledgeType)}</p>
          ) : (
            <p className="text-xs text-destructive">{disabledReasons[s.name] ?? HEALTH_HINT[s.health]}</p>
          )}
          {ok && s.health === 'attention' && <p className="text-xs text-steel">Some documents could not be read; the rest are searchable.</p>}
        </div>
      </CommandItem>
    );
  };
  return (
    <Command className="rounded-md border">
      <CommandInput placeholder="Search knowledge sources..." />
      <CommandList className="max-h-56">
        <CommandEmpty>{loading ? 'Loading...' : 'No knowledge sources found.'}</CommandEmpty>
        {usable.length > 0 && <CommandGroup heading={`AVAILABLE · ${usable.length}`}>{usable.map((s) => row(s, true))}</CommandGroup>}
        {blocked.length > 0 && <CommandGroup heading={`UNAVAILABLE · ${blocked.length}`}>{blocked.map((s) => row(s, false))}</CommandGroup>}
      </CommandList>
    </Command>
  );
}
