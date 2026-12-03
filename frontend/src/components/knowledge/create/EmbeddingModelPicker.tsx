import { Check, TriangleAlert } from 'lucide-react';
import { Link } from 'react-router-dom';
import { useFormContext } from 'react-hook-form';
import { Combobox } from '@/components/ui/combobox';
import { Label } from '@/components/ui/label';
import { Button } from '@/components/ui/button';
import type { KnowledgeSourceFormValues } from '../types';
import { dimensionForModel } from './createSourceHelpers';
import { EmbeddingSizeField } from './EmbeddingSizeField';
import { useEmbeddingModels } from './useEmbeddingModels';

/** Model dropdown from configured providers, with the dimension filled in automatically. */
export function EmbeddingModelPicker() {
  const form = useFormContext<KnowledgeSourceFormValues>();
  const model = form.watch('embedding_model') ?? '';
  const dimension = form.watch('vector_dimension');
  const { options, ready, hasProvider } = useEmbeddingModels(true);
  const picked = dimensionForModel(model);

  const pick = (value: string) => {
    form.setValue('embedding_model', value, { shouldValidate: true, shouldDirty: true });
    const opt = options.find((o) => o.value === value);
    if (opt?.provider) form.setValue('embedding_provider', opt.provider, { shouldValidate: true });
    const dim = dimensionForModel(value);
    if (dim) form.setValue('vector_dimension', dim, { shouldValidate: true });
  };

  if (ready && !hasProvider) {
    return (
      <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-warning/40 bg-warning-tint px-3.5 py-2.5 text-xs text-warning" data-testid="no-provider-warning">
        <span>Smart search needs an AI provider with an embedding model. You can still pick Keyword.</span>
        <Button asChild size="sm" variant="outline">
          <Link to="/providers">
            <TriangleAlert className="mr-1.5 size-3.5" aria-hidden />
            Set up a provider
          </Link>
        </Button>
      </div>
    );
  }
  return (
    <div className="space-y-1.5">
      <Label htmlFor="embedding-model">Embedding model</Label>
      <Combobox
        options={options}
        value={model}
        onValueChange={pick}
        placeholder={ready ? 'Select a model...' : 'Loading models...'}
        searchPlaceholder="Search models..."
        emptyText="No models found."
      />
      <p className="text-xs text-steel">Lists the models from the providers you have set up.</p>
      {model && (
        picked ? (
          <p className="flex items-center gap-1.5 text-xs text-good" data-testid="dimension-note" title={`${dimension} dimensions`}>
            <Check className="size-3.5" aria-hidden />
            Size set automatically for this model
          </p>
        ) : (
          <p className="text-xs text-warning" data-testid="dimension-note">
            Dimension not known for this model. Set it under Advanced options.
          </p>
        )
      )}
      <EmbeddingSizeField />
    </div>
  );
}
