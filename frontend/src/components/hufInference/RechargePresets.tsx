import { cn } from '@/lib/utils';

export const RECHARGE_AMOUNTS = [5, 10, 25, 50] as const;
export const DEFAULT_RECHARGE_USD = 10;

interface Props {
  value: number;
  onChange: (amount: number) => void;
}

export function RechargePresets({ value, onChange }: Props) {
  return (
    <div role="radiogroup" aria-label="Recharge amount" className="flex flex-wrap gap-2">
      {RECHARGE_AMOUNTS.map((amount) => {
        const selected = amount === value;
        return (
          <button
            key={amount}
            type="button"
            role="radio"
            aria-checked={selected}
            onClick={() => onChange(amount)}
            className={cn(
              'rounded-md border px-3 py-1.5 text-sm',
              selected ? 'border-primary bg-primary/10 font-medium' : 'border-border'
            )}
          >
            ${amount}
            {amount === DEFAULT_RECHARGE_USD && (
              <span className="ml-1 text-xs text-muted-foreground">Recommended</span>
            )}
          </button>
        );
      })}
    </div>
  );
}
