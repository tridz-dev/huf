import { useEffect, useState } from 'react';
import type { UseFormReturn } from 'react-hook-form';
import { db } from '@/lib/frappe-sdk';
import { FormField, FormItem, FormLabel, FormControl, FormDescription, FormMessage } from '@/components/ui/form';
import { Input } from '@/components/ui/input';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Combobox } from '@/components/ui/combobox';
import type { KnowledgeSourceFormValues } from './types';

interface IngestionDecisionCardProps {
  form: UseFormReturn<KnowledgeSourceFormValues>;
}

/** Ingestion-time Decision Policy (tag chunks while indexing). Off unless a policy is chosen. */
export function IngestionDecisionCard({ form }: IngestionDecisionCardProps) {
  const [policyOptions, setPolicyOptions] = useState<Array<{ value: string; label: string }>>([]);

  useEffect(() => {
    db.getDocList('Decision Policy', { fields: ['name'], limit: 500 })
      .then((policies: Array<{ name: string }>) => {
        setPolicyOptions(policies.map((p) => ({ value: p.name, label: p.name })));
      })
      .catch((error: Error) => {
        console.error('Error loading policies:', error);
      });
  }, []);

  return (
    <Card>
      <CardHeader>
        <CardTitle>Knowledge Ingestion Decision</CardTitle>
        <CardDescription>Tag and filter chunks during ingestion using a Decision Policy</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-6 sm:grid-cols-2">
        <FormField
          control={form.control}
          name="ingestion_decision_policy"
          render={({ field }) => (
            <FormItem className="sm:col-span-2">
              <FormLabel>Decision Policy</FormLabel>
              <FormControl>
                <Combobox
                  options={policyOptions}
                  value={field.value ?? ''}
                  onValueChange={field.onChange}
                  placeholder="Select a policy..."
                  searchPlaceholder="Search policies..."
                  emptyText="No policies found."
                />
              </FormControl>
              <FormDescription>
                Decision Policy used to evaluate and tag chunks during ingestion. Leave empty to disable decision-based tagging.
              </FormDescription>
              <FormMessage />
            </FormItem>
          )}
        />

        {form.watch('ingestion_decision_policy') && (
          <>
            <FormField
              control={form.control}
              name="ingestion_decision_mode"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>Decision Mode</FormLabel>
                  <Select onValueChange={field.onChange} value={field.value || 'Off'}>
                    <FormControl>
                      <SelectTrigger>
                        <SelectValue placeholder="Select mode" />
                      </SelectTrigger>
                    </FormControl>
                    <SelectContent>
                      <SelectItem value="Off">Off</SelectItem>
                      <SelectItem value="Shadow">Shadow</SelectItem>
                      <SelectItem value="Enforce">Enforce</SelectItem>
                    </SelectContent>
                  </Select>
                  <FormDescription>
                    Off: no evaluation. Shadow: log only, no tags. Enforce: evaluate and tag chunks.
                  </FormDescription>
                  <FormMessage />
                </FormItem>
              )}
            />

            {form.watch('ingestion_decision_mode') === 'Enforce' && (
              <FormField
                control={form.control}
                name="ingestion_tag_field"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>Tag Field</FormLabel>
                    <FormControl>
                      <Input
                        placeholder="e.g. decision_classification"
                        {...field}
                        value={field.value ?? ''}
                      />
                    </FormControl>
                    <FormDescription>
                      Metadata field name where decision tags are stored in chunk metadata.
                    </FormDescription>
                    <FormMessage />
                  </FormItem>
                )}
              />
            )}
          </>
        )}
      </CardContent>
    </Card>
  );
}
