import { Info } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import type { SourceNote } from '@/lib/cost/costSourceNote';
import { cn } from '@/lib/utils';

export type CostSourceNoteVariant = 'inline' | 'tooltip' | 'badge';

interface Props {
  note: SourceNote;
  /** inline: small text line. tooltip: an info icon with the note on hover. badge: a pill with the note on hover. */
  variant?: CostSourceNoteVariant;
  className?: string;
}

function fullText(note: SourceNote): string {
  return note.discountText ? `${note.text} ${note.discountText}` : note.text;
}

const BADGE_VARIANT: Record<SourceNote['kind'], 'pill-success' | 'pill-warning' | 'pill-neutral' | 'pill-info'> = {
  provider_reported: 'pill-success',
  custom: 'pill-info',
  mixed: 'pill-info',
  estimated: 'pill-neutral',
  missing: 'pill-neutral',
  local: 'pill-neutral',
  unpriced: 'pill-warning',
};

/** Says where a cost number came from and that it is an estimate unless the provider billed it. */
export function CostSourceNote({ note, variant = 'inline', className }: Props) {
  const text = fullText(note);
  if (variant === 'inline') {
    return (
      <p data-testid="cost-source-note" className={cn('text-meta text-steel', className)}>
        {text}
      </p>
    );
  }
  return (
    <TooltipProvider>
      <Tooltip>
        <TooltipTrigger asChild>
          {variant === 'badge' ? (
            <span data-testid="cost-source-note" className={className}>
              <Badge variant={BADGE_VARIANT[note.kind]}>{note.label}</Badge>
            </span>
          ) : (
            <span
              data-testid="cost-source-note"
              aria-label={text}
              className={cn('inline-flex align-middle text-steel-soft', className)}
            >
              <Info className="h-3.5 w-3.5" aria-hidden="true" />
            </span>
          )}
        </TooltipTrigger>
        <TooltipContent className="max-w-xs">{text}</TooltipContent>
      </Tooltip>
    </TooltipProvider>
  );
}
