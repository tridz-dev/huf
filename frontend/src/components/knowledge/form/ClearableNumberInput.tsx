import { forwardRef, useEffect, useState, type ComponentPropsWithoutRef } from 'react';
import { Input } from '@/components/ui/input';

type Props = Omit<ComponentPropsWithoutRef<typeof Input>, 'value' | 'onChange' | 'type'> & {
  value: number | null | undefined;
  onChange: (v: number | undefined) => void;
};

/**
 * Number input that stays empty when cleared. react-hook-form shows the default
 * again when a value becomes undefined, so the typed text lives here.
 * Extra props (id, aria-* from FormControl) are forwarded so the label stays linked.
 */
export const ClearableNumberInput = forwardRef<HTMLInputElement, Props>(function ClearableNumberInput(
  { value, onChange, ...rest },
  ref,
) {
  const [raw, setRaw] = useState(value == null ? '' : String(value));
  useEffect(() => {
    const shown = raw === '' ? undefined : Number(raw);
    if ((value ?? undefined) !== shown) setRaw(value == null ? '' : String(value));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value]);
  return (
    <Input
      {...rest}
      ref={ref}
      type="number"
      value={raw}
      onChange={(e) => {
        setRaw(e.target.value);
        onChange(e.target.value === '' ? undefined : Number(e.target.value));
      }}
    />
  );
});
