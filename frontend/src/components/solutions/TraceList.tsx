import { CheckCircle2, Info, MinusCircle } from 'lucide-react';
import { cn } from '@/lib/utils';
import type { TraceLine } from './useTestChat';

const STYLES: Record<TraceLine['k'], string> = {
  win: 'border-primary/30 bg-primary/10 text-foreground font-medium',
  skip: 'border-border text-steel',
  info: 'border-border bg-muted text-steel',
};

const ICONS = { win: CheckCircle2, skip: MinusCircle, info: Info } as const;

const MARKS: Record<TraceLine['k'], string> = { win: 'Won', skip: 'Skipped', info: 'Note' };

export function TraceList({ trace }: { trace: TraceLine[] }) {
  if (trace.length === 0) {
    return <p className="text-sm text-steel">Send a message to see how it was routed.</p>;
  }
  return (
    <ul className="flex flex-col gap-1.5" aria-label="Routing trace">
      {trace.map((line, i) => {
        const Icon = ICONS[line.k];
        return (
        <li
          key={i}
          data-kind={line.k}
          className={cn('flex items-start gap-2 rounded-md border px-2.5 py-1.5 text-sm', STYLES[line.k])}
        >
          <Icon className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          <span>
            <span className="sr-only">{MARKS[line.k]}: </span>
            {line.t}
          </span>
        </li>
        );
      })}
    </ul>
  );
}
