import { apiCall } from '@/lib/api';

export interface EmbeddingOptions {
  providers: Array<{ name: string; label: string }>;
  models: Array<{ model_name: string; provider: string; model_id?: string }>;
}

/** Models of the AI providers that are set up (have a key, or a local URL). */
export function getEmbeddingOptions(): Promise<EmbeddingOptions> {
  return apiCall<EmbeddingOptions>('huf.ai.knowledge.api.embedding_models.get_embedding_options', undefined, { verb: 'GET' });
}
