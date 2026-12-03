import type { Control } from 'react-hook-form';
import type { z } from 'zod';
import type { executionProfileSchema } from './executionProfileSchema';
import { FormControl, FormDescription, FormField, FormItem, FormLabel, FormMessage } from '@/components/ui/form';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';

export function IsolationTierField({ control }: { control: Control<z.infer<typeof executionProfileSchema>> }) {
  return (
    <FormField
      control={control}
      name="isolation_tier"
      render={({ field }) => (
        <FormItem>
          <FormLabel>Isolation tier</FormLabel>
          <Select onValueChange={field.onChange} value={field.value}>
            <FormControl>
              <SelectTrigger>
                <SelectValue placeholder="Select isolation tier" />
              </SelectTrigger>
            </FormControl>
            <SelectContent>
              <SelectItem value="Trusted">Trusted</SelectItem>
              <SelectItem value="Restricted">Restricted</SelectItem>
            </SelectContent>
          </Select>
          <FormDescription>SSH and Docker tools require a Trusted profile. Untrusted needs a hardened container provider.</FormDescription>
          <FormMessage />
        </FormItem>
      )}
    />
  );
}
