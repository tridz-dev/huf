import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';

export interface PickOption {
  value: string;
  label: string;
}

interface PickSelectProps {
  label: string;
  value: string;
  onChange: (value: string) => void;
  options: PickOption[];
  placeholder?: string;
}

/** A labelled single-choice dropdown built on the shared Select. */
export function PickSelect({ label, value, onChange, options, placeholder }: PickSelectProps) {
  return (
    <Select value={value} onValueChange={onChange}>
      <SelectTrigger aria-label={label} className="min-w-[10rem]">
        <SelectValue placeholder={placeholder} />
      </SelectTrigger>
      <SelectContent>
        {options.map((o) => (
          <SelectItem key={o.value} value={o.value}>
            {o.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
