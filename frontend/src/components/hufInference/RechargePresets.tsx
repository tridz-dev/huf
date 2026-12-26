import { useState } from 'react';
import { Input } from '@/components/ui/input';
import { cn } from '@/lib/utils';
import { useRechargeTerms } from './rechargeTerms';
import {
  DEFAULT_RECHARGE_USD,
  RECHARGE_PRESETS,
  WALLET_COPY,
  fmt,
  formatUsd,
  minRechargeUsd,
} from './walletCopy';

export const RECHARGE_AMOUNTS = RECHARGE_PRESETS;
export { DEFAULT_RECHARGE_USD };

interface Props {
  value: number;
  onChange: (amount: number) => void;
  disabled?: boolean;
}

const isPreset = (n: number) => (RECHARGE_PRESETS as readonly number[]).includes(n);

export function RechargePresets({ value, onChange, disabled }: Props) {
  const [other, setOther] = useState(!isPreset(value));
  const [text, setText] = useState(isPreset(value) ? '' : String(value));
  const min = minRechargeUsd(useRechargeTerms());
  const tooLow = other && !(value > 0 && value >= min);
  const presets = RECHARGE_PRESETS.filter((a) => a >= min);

  const optionClass = (selected: boolean) =>
    cn(
      'relative flex min-w-[64px] flex-1 flex-col items-center rounded-md border px-3 py-2 text-sm text-ink transition-colors disabled:opacity-50',
      selected ? 'border-signal bg-[color-mix(in_srgb,var(--signal)_12%,transparent)] font-medium' : 'border-line hover:border-steel',
    );

  return (
    <div className="space-y-2">
      <div
        role="radiogroup"
        aria-label={WALLET_COPY.amount_label}
        className="flex flex-wrap gap-2 pt-2"
        onKeyDown={(e) => {
          const keys = ['ArrowRight', 'ArrowDown', 'ArrowLeft', 'ArrowUp'];
          if (!keys.includes(e.key)) return;
          const radios = Array.from(e.currentTarget.querySelectorAll<HTMLButtonElement>('[role="radio"]:not(:disabled)'));
          const i = radios.indexOf(document.activeElement as HTMLButtonElement);
          if (i < 0) return;
          e.preventDefault();
          const step = e.key === 'ArrowRight' || e.key === 'ArrowDown' ? 1 : -1;
          const next = radios[(i + step + radios.length) % radios.length];
          next.focus();
          next.click();
        }}
      >
        {presets.map((amount) => (
          <button
            key={amount}
            type="button"
            role="radio"
            tabIndex={!other && amount === value ? 0 : -1}
            aria-checked={!other && amount === value}
            disabled={disabled}
            onClick={() => {
              setOther(false);
              onChange(amount);
            }}
            className={optionClass(!other && amount === value)}
          >
            <span>{formatUsd(amount).replace('.00', '')}</span>
            {amount === DEFAULT_RECHARGE_USD && (
              <span className="absolute -top-2 left-1/2 -translate-x-1/2 whitespace-nowrap rounded-full bg-signal px-1.5 text-[10px] font-medium leading-4 text-white">{WALLET_COPY.amount_recommended}</span>
            )}
          </button>
        ))}
        <button
          type="button"
          role="radio"
          tabIndex={other ? 0 : -1}
          aria-checked={other}
          disabled={disabled}
          onClick={() => {
            setOther(true);
            const n = Number(text);
            onChange(Number.isFinite(n) && text !== '' ? n : 0);
          }}
          className={optionClass(other)}
        >
          {WALLET_COPY.amount_other}
        </button>
      </div>
      {other && (
        <div>
          <Input
            type="number"
            inputMode="decimal"
            min={min || undefined}
            step="1"
            aria-label={WALLET_COPY.amount_other}
            aria-invalid={tooLow}
            disabled={disabled}
            value={text}
            onChange={(e) => {
              setText(e.target.value);
              const n = Number(e.target.value);
              onChange(Number.isFinite(n) && e.target.value !== '' ? n : 0);
            }}
          />
          {tooLow && (
            <p aria-live="polite" className="mt-1 text-xs text-destructive">
              {fmt('amount_min_error', { min: formatUsd(min).replace('.00', '') })}
            </p>
          )}
        </div>
      )}
    </div>
  );
}
