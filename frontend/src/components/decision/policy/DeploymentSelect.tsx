import { Select, SelectContent, SelectGroup, SelectItem, SelectLabel, SelectTrigger, SelectValue } from '@/components/ui/select';

interface Dep { name: string }

/** Deployment picker: usable options first, then a muted, disabled group that says why. */
export function DeploymentSelect({ n, value, onChange, usable, unusable, labels }: {
  n: 1 | 2;
  value: string;
  onChange: (v: string) => void;
  usable: Dep[];
  unusable: Array<Dep & { reason: string }>;
  labels: Record<string, string>;
}) {
  return (
    <Select value={value} onValueChange={onChange}>
      <SelectTrigger aria-label={`Deployment ${n}`}>
        <SelectValue placeholder={`Select ${n === 1 ? 'first' : 'second'} deployment…`} />
      </SelectTrigger>
      <SelectContent>
        {usable.map((dep) => (
          <SelectItem key={dep.name} value={dep.name}>{labels[dep.name]}</SelectItem>
        ))}
        {unusable.length > 0 && (
          <SelectGroup>
            <SelectLabel className="text-steel-soft">Not available</SelectLabel>
            {unusable.map((dep) => (
              <SelectItem key={dep.name} value={dep.name} disabled className="text-steel-soft">
                {labels[dep.name]} ({dep.reason})
              </SelectItem>
            ))}
          </SelectGroup>
        )}
      </SelectContent>
    </Select>
  );
}
