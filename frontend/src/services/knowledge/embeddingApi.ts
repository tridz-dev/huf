import { call } from '@/lib/frappe-sdk';

export interface EmbeddingOptions {
  providers: Array<{ name: string; label: string }>;
  models: Array<{ model_name: string; provider: string }>;
}

/** Models of the AI providers that are set up (have a key, or a local URL). */
export async function getEmbeddingOptions(): Promise<EmbeddingOptions> {
  const res = (await call.get('huf.ai.knowledge.api.embedding_models.get_embedding_options')) as { message?: EmbeddingOptions } & EmbeddingOptions;
  return res.message ?? res;
}
