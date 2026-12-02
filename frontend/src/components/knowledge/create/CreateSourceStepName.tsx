import { useFormContext } from 'react-hook-form';
import { FormField, FormItem, FormLabel, FormControl, FormMessage } from '@/components/ui/form';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from '@/components/ui/accordion';
import type { KnowledgeSourceFormValues } from '../types';
import { CreateSourceAdvanced } from './CreateSourceAdvanced';
import { SearchSetup } from './SearchSetup';

export function CreateSourceStepName() {
  const form = useFormContext<KnowledgeSourceFormValues>();
  return (
    <div className="space-y-5">
      <FormField
        control={form.control}
        name="source_name"
        render={({ field }) => (
          <FormItem>
            <FormLabel>Name</FormLabel>
            <FormControl>
              <Input placeholder="e.g. Product handbook" autoFocus {...field} />
            </FormControl>
            <FormMessage />
          </FormItem>
        )}
      />
      <FormField
        control={form.control}
        name="description"
        render={({ field }) => (
          <FormItem>
            <FormLabel>Description (optional)</FormLabel>
            <FormControl>
              <Textarea rows={2} placeholder="What knowledge does this hold?" {...field} value={field.value ?? ''} />
            </FormControl>
            <FormMessage />
          </FormItem>
        )}
      />
    </div>
  );
}

/** Step 2: how to search, plus the advanced options. */
export function CreateSourceStepSearch() {
  return (
    <div className="space-y-5">
      <SearchSetup />
      <Accordion type="single" collapsible>
        <AccordionItem value="advanced" className="border-b-0">
          <AccordionTrigger className="text-sm">Advanced options</AccordionTrigger>
          <AccordionContent>
            <CreateSourceAdvanced />
          </AccordionContent>
        </AccordionItem>
      </Accordion>
    </div>
  );
}
