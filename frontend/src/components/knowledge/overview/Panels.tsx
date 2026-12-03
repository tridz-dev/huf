/** Small building blocks shared by the Overview panels. */
import type { ReactNode } from 'react';
import { cn } from '@/lib/utils';

export function Panel({ title, aside, children, className }: { title: string; aside?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={cn('min-w-0 rounded-xl border border-line bg-panel p-4', className)}>
      <h2 className="mb-3 flex items-center justify-between text-eyebrow uppercase text-steel">
        <span>{title}</span>
        {aside && <span className="normal-case tracking-normal">{aside}</span>}
      </h2>
      {children}
    </section>
  );
}

/** A panel's honest empty state: the data does not exist, which is not the same as zero. */
export function NotAvailable({ reason }: { reason: string }) {
  return (
    <p className="text-ui-text text-steel" data-testid="not-available">
      Not available. <span className="text-micro">{reason}</span>
    </p>
  );
}

export function Stat({ value, label, note, tone }: { value: string; label: string; note?: string | null; tone?: 'good' | 'bad' | 'neutral' | 'signal' }) {
  const color = tone === 'good' ? 'text-good' : tone === 'bad' ? 'text-destructive' : tone === 'signal' ? 'text-signal-ink' : 'text-ink';
  return (
    <div>
      <b className={cn('block text-subtitle font-semibold tabular-nums', color)}>{value}</b>
      <span className="text-micro text-steel">{label}</span>
      {note && <em className="block text-micro not-italic text-steel">{note}</em>}
    </div>
  );
}
