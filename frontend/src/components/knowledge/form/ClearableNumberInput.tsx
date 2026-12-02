import { useEffect, useState } from 'react';
import { Input } from '@/components/ui/input';

/**
 * Number input that stays empty when cleared. react-hook-form shows the default
 * again when a value becomes undefined, so the typed text lives here.
 */
export function ClearableNumberInput({
  value,
  onChange,
  placeholder,
  name,
}: {
  value: number | null | undefined;
  onChange: (v: number | undefined) => void;
  placeholder?: string;
  name?: string;
}) {
  const [raw, setRaw] = useState(value == null ? '' : String(value));
  useEffect(() => {
    if (value != null && Number(raw) !== value) setRaw(String(value));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value]);
  return (
    <Input
      type="number"
      name={name}
      placeholder={placeholder}
      value={raw}
      onChange={(e) => {
        setRaw(e.target.value);
        onChange(e.target.value === '' ? undefined : Number(e.target.value));
      }}
    />
  );
}
