import { isVectorKnowledgeType } from '@/data/knowledge';
import type { KnowledgeSourceDoc } from '@/types/knowledge.types';
import type { KnowledgeSourceFormValues } from '../types';

export const CREATE_SOURCE_DEFAULTS: KnowledgeSourceFormValues = {
  source_name: '',
  description: '',
  knowledge_type: 'sqlite_fts',
  scope: 'Site',
  storage_mode: 'Frappe File',
  chunk_size: 512,
  chunk_overlap: 50,
  disabled: false,
  embedding_model: '',
  vector_dimension: 1536,
  embedding_provider: '',
  chroma_mode: 'File',
  chroma_host: 'localhost',
  chroma_port: 8000,
  chroma_ssl: false,
  pgvector_connection_mode: 'External PostgreSQL',
  pgvector_table_name: 'huf_knowledge_vectors',
  pgvector_distance_metric: 'cosine',
  pgvector_index_type: 'hnsw',
  pgvector_host: 'localhost',
  pgvector_port: 5432,
  pgvector_database: '',
  pgvector_user: '',
  pgvector_password: '',
  pgvector_sslmode: 'prefer',
  advanced_config: {},
};

/** Known embedding model output sizes (matched by substring, longest first). */
const KNOWN_DIMENSIONS: Array<[string, number]> = [
  ['gemini-embedding-001', 3072],
  ['text-embedding-005', 768],
  ['embed-english-light-v3', 384],
  ['text-embedding-3-large', 3072],
  ['text-embedding-3-small', 1536],
  ['text-embedding-ada-002', 1536],
  ['text-embedding-004', 768],
  ['embed-english-v3', 1024],
  ['embed-multilingual-v3', 1024],
  ['all-minilm', 384],
  ['nomic-embed-text', 768],
];

export function dimensionForModel(model: string): number | undefined {
  const m = model.toLowerCase();
  return KNOWN_DIMENSIONS.find(([key]) => m.includes(key))?.[1];
}

export const NO_PROVIDER_MESSAGE = 'Choose an AI provider for this embedding model.';

/** A model without a provider is sent to the wrong service, so Smart search needs both. */
export function embeddingProviderProblem(type: string | undefined, model: string, provider: string | undefined): string | null {
  // A local Ollama model needs no provider: the server falls back to the site's ollama_api_base.
  if (/^ollama(_chat)?\//i.test(model.trim())) return null;
  return isSmartSearch(type) && model.trim() && !provider?.trim() ? NO_PROVIDER_MESSAGE : null;
}

/** Models whose APIs accept a reduced output size (mirrors the backend list). */
export function supportsEmbeddingSize(model: string): boolean {
  return /text-embedding-3|gemini-embedding/i.test(model);
}

export function embeddingSizeProblem(model: string, size: number | undefined | null): string | null {
  if (!size) return null;
  if (!supportsEmbeddingSize(model)) return `${model || 'This model'} does not support a custom embedding size. Leave it empty.`;
  return null;
}

export function looksLikeEmbeddingModel(name: string): boolean {
  return /embed/i.test(name);
}

export function isSmartSearch(type: string | undefined): boolean {
  return !!type && isVectorKnowledgeType(type);
}

export function buildCreatePayload(v: KnowledgeSourceFormValues): Partial<KnowledgeSourceDoc> {
  return {
    source_name: v.source_name.trim(),
    description: v.description || '',
    knowledge_type: v.knowledge_type,
    scope: v.scope,
    storage_mode: v.storage_mode as KnowledgeSourceDoc['storage_mode'],
    chunk_size: v.chunk_size,
    chunk_overlap: v.chunk_overlap,
    disabled: 0,
    embedding_model: v.embedding_model || '',
    vector_dimension: v.vector_dimension ?? 1536,
    embedding_dimensions: v.embedding_dimensions ?? 0,
    embedding_provider: v.embedding_provider || '',
    chroma_mode: v.chroma_mode,
    chroma_host: v.chroma_host || '',
    chroma_port: v.chroma_port ?? 8000,
    chroma_ssl: v.chroma_ssl ? 1 : 0,
    pgvector_connection_mode: v.pgvector_connection_mode,
    pgvector_table_name: v.pgvector_table_name || 'huf_knowledge_vectors',
    pgvector_distance_metric: v.pgvector_distance_metric,
    pgvector_index_type: v.pgvector_index_type,
    pgvector_host: v.pgvector_host || '',
    pgvector_port: v.pgvector_port ?? 5432,
    pgvector_database: v.pgvector_database || '',
    pgvector_user: v.pgvector_user || '',
    pgvector_password: v.pgvector_password || '',
    pgvector_sslmode: v.pgvector_sslmode,
    advanced_config: JSON.stringify(v.advanced_config || {}),
  } as Partial<KnowledgeSourceDoc>;
}

/** The three choices of "How should we search?". */
export type SearchMode = 'keyword' | 'smart' | 'external';

/** Backends that need a connection to a database you run (or a hosted one). */
export const EXTERNAL_BACKENDS = ['chroma', 'pgvector', 'redis', 'weaviate', 'pinecone'] as const;

export function searchModeOf(type: string | undefined): SearchMode {
  if (!type || type === 'sqlite_fts') return 'keyword';
  return (EXTERNAL_BACKENDS as readonly string[]).includes(type) ? 'external' : 'smart';
}
