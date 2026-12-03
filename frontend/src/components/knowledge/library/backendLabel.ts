const LABELS: Record<string, string> = {
  sqlite_fts: 'Keyword',
  sqlite_vec: 'Smart',
  sqlite_hybrid: 'Keyword + Smart',
  chroma: 'Chroma',
  pgvector: 'pgvector',
  redis: 'Redis',
  zvec: 'Zvec',
  weaviate: 'Weaviate',
  faiss: 'FAISS',
  pinecone: 'Pinecone',
};

/** Short chip text naming where a source's search index lives. */
export function backendLabel(knowledgeType?: string | null): string {
  if (!knowledgeType) return '';
  return LABELS[knowledgeType] ?? knowledgeType;
}
