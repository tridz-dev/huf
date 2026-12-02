import type { ReactNode } from 'react';
import { useFormContext } from 'react-hook-form';
import { FormField, FormItem, FormLabel, FormControl, FormDescription, FormMessage } from '@/components/ui/form';
import { Input } from '@/components/ui/input';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { knowledgeTypes, knowledgeScopes } from '@/data/knowledge';
import type { KnowledgeSourceFormValues } from '../types';
import { AdvancedConfigFields } from '../form/AdvancedConfigFields';
import { CREATE_SOURCE_DEFAULTS, isSmartSearch } from './createSourceHelpers';

type Name = keyof KnowledgeSourceFormValues;

export function TextField({
  name,
  label,
  hint,
  type = 'text',
  className,
  labelExtra,
}: {
  name: Name;
  label: string;
  hint?: string;
  type?: 'text' | 'number' | 'password';
  className?: string;
  labelExtra?: ReactNode;
}) {
  const { control } = useFormContext<KnowledgeSourceFormValues>();
  return (
    <FormField
      control={control}
      name={name}
      render={({ field }) => (
        <FormItem className={className}>
          <div className="flex items-center gap-2">
            <FormLabel>{label}</FormLabel>
            {labelExtra}
          </div>
          <FormControl>
            <Input
              type={type}
              {...field}
              value={(field.value as string | number | undefined) ?? ''}
              onChange={(e) =>
                field.onChange(type === 'number' ? (e.target.value === '' ? undefined : Number(e.target.value)) : e.target.value)
              }
            />
          </FormControl>
          {hint && <FormDescription>{hint}</FormDescription>}
          <FormMessage />
        </FormItem>
      )}
    />
  );
}

export function SelectField({
  name,
  label,
  options,
  hint,
}: {
  name: Name;
  label: string;
  options: ReadonlyArray<{ label: string; value: string }>;
  hint?: ReactNode;
}) {
  const { control } = useFormContext<KnowledgeSourceFormValues>();
  return (
    <FormField
      control={control}
      name={name}
      render={({ field }) => (
        <FormItem>
          <FormLabel>{label}</FormLabel>
          <Select value={String(field.value ?? '')} onValueChange={field.onChange}>
            <FormControl>
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
            </FormControl>
            <SelectContent>
              {options.map((o) => (
                <SelectItem key={o.value} value={o.value}>
                  {o.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          {hint && <FormDescription>{hint}</FormDescription>}
          <FormMessage />
        </FormItem>
      )}
    />
  );
}

/** Connection fields of the chosen external database (Chroma, PostgreSQL, or the backend's own schema). */
export function BackendConnectionFields() {
  const { watch } = useFormContext<KnowledgeSourceFormValues>();
  const type = watch('knowledge_type');
  const chromaMode = watch('chroma_mode');
  const pgMode = watch('pgvector_connection_mode');
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      {type === 'chroma' && (
        <>
          <SelectField
            name="chroma_mode"
            label="Chroma mode"
            options={[
              { label: 'File', value: 'File' },
              { label: 'Server', value: 'Server' },
            ]}
          />
          {chromaMode === 'Server' && (
            <>
              <TextField name="chroma_host" label="Chroma host" />
              <TextField name="chroma_port" label="Chroma port" type="number" />
            </>
          )}
        </>
      )}
      {type === 'pgvector' && (
        <>
          <SelectField
            name="pgvector_connection_mode"
            label="PostgreSQL connection"
            options={[
              { label: 'External PostgreSQL', value: 'External PostgreSQL' },
              { label: 'Site PostgreSQL', value: 'Site PostgreSQL' },
            ]}
          />
          <TextField name="pgvector_table_name" label="Table name" />
          {pgMode === 'External PostgreSQL' && (
            <>
              <TextField name="pgvector_host" label="Host" />
              <TextField name="pgvector_port" label="Port" type="number" />
              <TextField name="pgvector_database" label="Database" />
              <TextField name="pgvector_user" label="User" />
              <TextField name="pgvector_password" label="Password" type="password" />
            </>
          )}
        </>
      )}
      <div className="sm:col-span-2">
        <AdvancedConfigFields knowledgeType={type} />
      </div>
    </div>
  );
}

/** Body of the "Advanced options" accordion. Technical terms are allowed here. */
export function CreateSourceAdvanced() {
  const { watch } = useFormContext<KnowledgeSourceFormValues>();
  const smart = isSmartSearch(watch('knowledge_type'));
  return (
    <div className="space-y-5">
      <Group title="Access and backend">
        <SelectField name="scope" label="Who can use it" options={knowledgeScopes} />
        <SelectField name="knowledge_type" label="Search backend" options={knowledgeTypes} />
        {smart && (
          <>
            <TextField name="embedding_model" label="Embedding model (LiteLLM id)" hint="e.g. openai/text-embedding-3-small" />
            <TextField name="vector_dimension" label="Vector dimension" type="number" hint="Must match the model output size" />
          </>
        )}
      </Group>
      <Group title="Chunking">
        <ResetNumber name="chunk_size" label="Chunk size" fallback={CREATE_SOURCE_DEFAULTS.chunk_size} hint="Tokens per chunk." />
        <ResetNumber name="chunk_overlap" label="Chunk overlap" fallback={CREATE_SOURCE_DEFAULTS.chunk_overlap} hint="Tokens shared between neighbouring chunks." />
      </Group>
    </div>
  );
}

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="rounded-xl border border-border bg-card px-4 pb-1 pt-3">
      <h3 className="mb-3 text-xs font-semibold uppercase tracking-wider text-steel">{title}</h3>
      <div className="grid gap-4 pb-3 sm:grid-cols-2">{children}</div>
    </section>
  );
}

/** Number field that marks itself edited and offers "Reset to <default>". */
function ResetNumber({ name, label, fallback, hint }: { name: 'chunk_size' | 'chunk_overlap'; label: string; fallback: number; hint: string }) {
  const { watch, setValue } = useFormContext<KnowledgeSourceFormValues>();
  const value = watch(name);
  const edited = value !== fallback;
  const extra = edited ? (
    <>
      <span className="rounded-full bg-warning-tint px-2 py-0.5 text-meta text-warning">Edited</span>
      <button type="button" className="ml-auto text-xs text-signal-ink hover:underline" onClick={() => setValue(name, fallback, { shouldValidate: true })}>
        Reset to {fallback}
      </button>
    </>
  ) : null;
  return (
    <div>
      <TextField name={name} label={label} type="number" hint={hint} labelExtra={extra} />
    </div>
  );
}
