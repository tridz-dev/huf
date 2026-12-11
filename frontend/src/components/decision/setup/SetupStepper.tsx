import { Check } from 'lucide-react';
import { cn } from '@/lib/utils';
import { WIZARD_STEPS, type WizardStep } from './setupState';

/** Numbered progress for the setup wizard. Done steps get a check; the current one is marked for screen readers. */
export function SetupStepper({ current }: { current: WizardStep }) {
  return (
    <ol aria-label="Setup steps" className="flex flex-wrap items-center gap-x-4 gap-y-2 text-ui-text">
      {WIZARD_STEPS.map((label, index) => {
        const done = index < current;
        const active = index === current;
        return (
          <li
            key={label}
            aria-current={active ? 'step' : undefined}
            className={cn('flex items-center gap-2', active ? 'text-ink' : 'text-steel')}
          >
            <span
              aria-hidden="true"
              className={cn(
                'flex h-5 w-5 items-center justify-center rounded-full border text-micro font-mono',
                active ? 'border-ink bg-ink text-paper' : done ? 'border-good text-good' : 'border-line text-steel-soft'
              )}
            >
              {done ? <Check className="h-3 w-3" /> : index + 1}
            </span>
            <span>
              {label}
              {done && <span className="sr-only"> (done)</span>}
            </span>
          </li>
        );
      })}
    </ol>
  );
}
