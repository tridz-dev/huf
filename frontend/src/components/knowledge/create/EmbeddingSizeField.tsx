import { useFormContext } from 'react-hook-form';
import { Label } from '@/components/ui/label';
import { ClearableNumberInput } from '../form/ClearableNumberInput';
import type { KnowledgeSourceFormValues } from '../types';
import { dimensionForModel, embeddingSizeProblem, supportsEmbeddingSize } from './createSourceHelpers';

/** Optional "Embedding size". Empty = the model default; the stored vector dimension follows the choice. */
export function EmbeddingSizeField() {
  const form = useFormContext<KnowledgeSourceFormValues>();
  const model = form.watch('embedding_model') ?? '';
  const size = form.watch('embedding_dimensions');
  if (!model) return null;
  const problem = embeddingSizeProblem(model, size);
  const change = (value: number | undefined) => {
    form.setValue('embedding_dimensions', value, { shouldDirty: true, shouldValidate: true });
    const next = value ?? dimensionForModel(model);
    if (next) form.setValue('vector_dimension', next, { shouldDirty: true, shouldValidate: true });
  };
  return (
    <div className="space-y-1.5" data-testid="embedding-size">
      <Label htmlFor="embedding-size">Embedding size (optional)</Label>
      <ClearableNumberInput
        id="embedding-size"
        name="embedding_dimensions"
        placeholder="Model default"
        value={size}
        onChange={change}
        disabled={!supportsEmbeddingSize(model) && !size}
      />
      {problem ? (
        <p role="alert" className="text-xs text-warning" data-testid="embedding-size-note">{problem}</p>
      ) : (
        <p className="text-xs text-steel" data-testid="embedding-size-note">
          {supportsEmbeddingSize(model)
            ? 'A smaller size searches faster and stores less. Leave empty for the model default.'
            : 'This model has a fixed size.'}
        </p>
      )}
    </div>
  );
}
