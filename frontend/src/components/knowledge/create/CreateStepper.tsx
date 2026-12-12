import { cn } from '@/lib/utils';

const STEPS = ['Name', 'Search', 'Content', 'Test', 'Attach'];

/** "1 Name · 2 Search · 3 Content · 4 Test · 5 Attach" progress indicator for the create flow. */
export function CreateStepper({ step }: { step: 1 | 2 | 3 | 4 | 5 }) {
  return (
    <ol className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm" data-testid="create-stepper" aria-label="Steps">
      {STEPS.map((label, i) => (
        <li key={label} className={cn('flex items-center gap-2', i + 1 === step ? 'font-medium text-ink' : i + 1 < step ? 'text-steel' : 'text-steel-soft')} aria-current={i + 1 === step ? 'step' : undefined}>
          {i > 0 && <span aria-hidden>·</span>}
          <span className={cn(i + 1 === step && 'rounded-full bg-paper-deep px-2.5 py-0.5 ring-1 ring-inset ring-border')}>
            {i + 1 < step ? '✓' : i + 1} {label}
          </span>
        </li>
      ))}
    </ol>
  );
}
