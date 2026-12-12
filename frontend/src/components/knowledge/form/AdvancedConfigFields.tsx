import { forwardRef, useEffect, useState, type ComponentProps } from 'react';
import { useFormContext, useWatch } from 'react-hook-form';
import { FormField, FormItem, FormLabel, FormControl, FormDescription, FormMessage } from '@/components/ui/form';
import { Input } from '@/components/ui/input';
import { Checkbox } from '@/components/ui/checkbox';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { getAdvancedConfigSchema, type AdvancedConfigSchemaEntry } from '@/services/knowledgeApi';
import type { KnowledgeSourceFormValues } from '../types';
import { isEntryVisible } from './visibleWhen';
import { patternError, PatternError } from './patternError';

interface AdvancedConfigFieldsProps {
  knowledgeType: string;
}

export function AdvancedConfigFields({ knowledgeType }: AdvancedConfigFieldsProps) {
  const { control, setValue, getValues } = useFormContext<KnowledgeSourceFormValues>();
  const [schema, setSchema] = useState<AdvancedConfigSchemaEntry[]>([]);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    getAdvancedConfigSchema(knowledgeType)
      .then((entries) => {
        if (cancelled) return;
        setSchema(entries || []);
      })
      .catch(() => {
        if (cancelled) return;
        setSchema([]);
      })
      .finally(() => {
        if (cancelled) return;
        setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [knowledgeType]);

  // Ensure defaults are present in form state when schema loads.
  useEffect(() => {
    const current = getValues('advanced_config') || {};
    const updates: Record<string, unknown> = {};
    for (const entry of schema) {
      if (entry.key in current) continue;
      updates[entry.key] = entry.default;
    }
    if (Object.keys(updates).length > 0) {
      setValue('advanced_config', { ...current, ...updates }, { shouldDirty: false });
    }
  }, [schema, getValues, setValue]);

  if (loading || schema.length === 0) {
    return null;
  }

  return (
    <div className="grid gap-6 sm:grid-cols-2">
      {schema.map((entry) => (
        <SchemaField key={entry.key} entry={entry} control={control} />
      ))}
    </div>
  );
}

interface SchemaFieldProps {
  entry: AdvancedConfigSchemaEntry;
  control: ReturnType<typeof useFormContext<KnowledgeSourceFormValues>>['control'];
}

/** Browsers reject fractions without a step: 0..1 ranges (alpha) step by 0.05, other fractional defaults accept any. */
function numberStep(entry: AdvancedConfigSchemaEntry): number | 'any' | undefined {
  if (entry.max !== undefined && entry.max <= 1) return 0.05;
  return typeof entry.default === 'number' && !Number.isInteger(entry.default) ? 'any' : undefined;
}

function SchemaField({ entry, control }: SchemaFieldProps) {
  const watchedValues = useWatch({ control });

  if (!isEntryVisible(entry, watchedValues as Record<string, unknown>)) return null;

  const fieldName = `advanced_config.${entry.key}` as `advanced_config.${string}`;

  switch (entry.type) {
    case 'boolean':
      return (
        <FormField
          control={control}
          name={fieldName}
          render={({ field }) => (
            <FormItem className="flex flex-row items-start space-x-3 space-y-0 sm:col-span-2">
              <FormControl>
                <Checkbox checked={Boolean(field.value)} onCheckedChange={field.onChange} />
              </FormControl>
              <div className="space-y-1 leading-none">
                <FormLabel>{entry.label}</FormLabel>
                {entry.help_text && <FormDescription>{entry.help_text}</FormDescription>}
              </div>
            </FormItem>
          )}
        />
      );

    case 'select':
      return (
        <FormField
          control={control}
          name={fieldName}
          render={({ field }) => (
            <FormItem>
              <FormLabel>{entry.label}</FormLabel>
              <Select onValueChange={field.onChange} value={String(field.value ?? entry.default ?? '')}>
                <FormControl>
                  <SelectTrigger>
                    <SelectValue placeholder={`Select ${entry.label.toLowerCase()}`} />
                  </SelectTrigger>
                </FormControl>
                <SelectContent>
                  {entry.options?.map((option) => (
                    <SelectItem key={option} value={option}>
                      {option}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              {entry.help_text && <FormDescription>{entry.help_text}</FormDescription>}
              <FormMessage />
            </FormItem>
          )}
        />
      );

    case 'number':
      return <NumberSchemaField entry={entry} control={control} />;

    case 'text':
    default:
      return (
        <FormField
          control={control}
          name={fieldName}
          render={({ field }) => (
            <FormItem>
              <FormLabel>{entry.label}</FormLabel>
              <FormControl>
                {entry.secret ? (
                  <SecretInput {...field} value={String(field.value ?? entry.default ?? '')} />
                ) : (
                  <Input {...field} type="text" value={String(field.value ?? entry.default ?? '')} />
                )}
              </FormControl>
              {entry.help_text && <FormDescription>{entry.help_text}</FormDescription>}
              <PatternError error={patternError(entry, field.value)} />
              <FormMessage />
            </FormItem>
          )}
        />
      );
  }
}

/** The server sends this instead of a stored secret; sending it back keeps the stored value. */
const SECRET_PLACEHOLDER = '********';

/** Masked by default, with a Show toggle. A saved secret is never sent to the page: leave the box empty to keep it. */
const SecretInput = forwardRef<HTMLInputElement, ComponentProps<typeof Input>>(function SecretInput(
  { value, onChange, ...rest },
  ref,
) {
  const [shown, setShown] = useState(false);
  const isSaved = value === SECRET_PLACEHOLDER;
  const [draft, setDraft] = useState('');
  return (
    <div className="relative">
      <Input
        {...rest}
        ref={ref}
        type={shown ? 'text' : 'password'}
        autoComplete="new-password"
        className="pr-16"
        value={isSaved ? draft : value}
        placeholder={isSaved ? 'Saved. Type to replace.' : rest.placeholder}
        onChange={(e) => {
          if (isSaved) {
            setDraft(e.target.value);
            if (e.target.value !== '') onChange?.(e);
            return;
          }
          onChange?.(e);
        }}
      />
      <button
        type="button"
        onClick={() => setShown((v) => !v)}
        aria-pressed={shown}
        className="absolute inset-y-0 right-2 text-xs font-medium text-signal-ink hover:underline"
      >
        {shown ? 'Hide' : 'Show'}
      </button>
    </div>
  );
});

/** Number field: clearing it leaves it empty (no snap-back), and an edited value offers "Reset to <default>". */
function NumberSchemaField({ entry, control }: SchemaFieldProps) {
  const fieldName = `advanced_config.${entry.key}` as `advanced_config.${string}`;
  return <FormField control={control} name={fieldName} render={({ field }) => <NumberInput entry={entry} value={field.value as number | undefined} onChange={field.onChange} />} />;
}

function NumberInput({ entry, value, onChange }: { entry: AdvancedConfigSchemaEntry; value: number | undefined; onChange: (v: number | undefined) => void }) {
  // react-hook-form shows the default again when a value becomes undefined, so the typed text lives here.
  const [raw, setRaw] = useState(value === undefined || value === null ? '' : String(value));
  useEffect(() => {
    if (value !== undefined && value !== null && Number(raw) !== value) setRaw(String(value));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value]);
  const hasDefault = entry.default !== undefined && entry.default !== null;
  const edited = hasDefault && value !== entry.default;
  return (
    <FormItem>
      <div className="flex items-center gap-2">
        <FormLabel>{entry.label}</FormLabel>
        {edited && (
          <button
            type="button"
            className="ml-auto text-xs text-signal-ink hover:underline"
            onClick={() => {
              setRaw(String(entry.default));
              onChange(entry.default as number);
            }}
          >
            Reset to {String(entry.default)}
          </button>
        )}
      </div>
      <FormControl>
        <Input
          type="number"
          min={entry.min}
          max={entry.max}
          step={numberStep(entry)}
          placeholder={hasDefault ? String(entry.default) : undefined}
          value={raw}
          onChange={(e) => {
            setRaw(e.target.value);
            onChange(e.target.value === '' ? undefined : Number(e.target.value));
          }}
        />
      </FormControl>
      {entry.help_text && <FormDescription>{entry.help_text}</FormDescription>}
      <FormMessage />
    </FormItem>
  );
}
