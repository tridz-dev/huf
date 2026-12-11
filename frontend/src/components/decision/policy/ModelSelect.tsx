import { Select, SelectContent, SelectGroup, SelectItem, SelectLabel, SelectTrigger, SelectValue } from '@/components/ui/select';
import type { DecisionModel } from '@/services/decision/decisionApi';
import { modelLabel, splitModels } from './deploymentPickers';

interface ModelSelectProps {
  value: string;
  onChange: (value: string) => void;
  models: DecisionModel[];
  ariaLabel?: string;
  id?: string;
  placeholder?: string;
  disabled?: boolean;
  className?: string;
  icon?: React.ReactNode;
}

/** Model picker: usable models first, then a muted, unselectable group that says why. */
export function ModelSelect({ value, onChange, models, ariaLabel, id, placeholder, disabled, className, icon }: ModelSelectProps) {
  const { usable, unusable } = splitModels(models);
  return (
    <Select value={value} onValueChange={onChange} disabled={disabled}>
      <SelectTrigger id={id} aria-label={ariaLabel} className={className} icon={icon}>
        <SelectValue placeholder={placeholder} />
      </SelectTrigger>
      <SelectContent>
        {usable.map((m) => (
          <SelectItem key={m.name} value={m.name}>{modelLabel(m)}</SelectItem>
        ))}
        {unusable.length > 0 && (
          <SelectGroup>
            <SelectLabel className="text-steel-soft">Not available</SelectLabel>
            {unusable.map((m) => (
              <SelectItem key={m.name} value={m.name} disabled className="text-steel-soft">
                {modelLabel(m)} ({m.reason})
              </SelectItem>
            ))}
          </SelectGroup>
        )}
      </SelectContent>
    </Select>
  );
}
