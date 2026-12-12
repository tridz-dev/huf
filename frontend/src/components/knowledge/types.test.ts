import { describe, expect, it } from 'vitest';
import { knowledgeSourceFormSchema } from './types';

const base = {
  source_name: 'Docs',
  knowledge_type: 'sqlite_fts',
  scope: 'Site',
  storage_mode: 'Frappe File',
  chunk_size: 512,
  chunk_overlap: 50,
  disabled: false,
  chroma_mode: 'File',
  chroma_ssl: false,
};

function issuePaths(input: Record<string, unknown>): string[] {
  const result = knowledgeSourceFormSchema.safeParse(input);
  return result.success ? [] : result.error.issues.map((i) => i.path.join('.'));
}

describe('knowledgeSourceFormSchema', () => {
  it('errors at vector_dimension when a vector type omits it', () => {
    const paths = issuePaths({ ...base, knowledge_type: 'sqlite_vec', embedding_model: 'm' });
    expect(paths).toContain('vector_dimension');
  });

  it('errors at chroma_port in Server mode when port is undefined', () => {
    const paths = issuePaths({
      ...base,
      knowledge_type: 'chroma',
      embedding_model: 'm',
      vector_dimension: 1536,
      chroma_mode: 'Server',
      chroma_host: 'localhost',
    });
    expect(paths).toContain('chroma_port');
    expect(paths).not.toContain('chroma_host');
  });

  it('leaves optional pgvector fields undefined for a non-vector type', () => {
    const result = knowledgeSourceFormSchema.safeParse({ ...base, knowledge_type: 'sqlite_fts' });
    expect(result.success).toBe(true);
    if (result.success) {
      expect(result.data.vector_dimension).toBeUndefined();
      expect(result.data.chroma_port).toBeUndefined();
      expect(result.data.pgvector_connection_mode).toBeUndefined();
      expect(result.data.pgvector_table_name).toBeUndefined();
      expect(result.data.pgvector_distance_metric).toBeUndefined();
      expect(result.data.pgvector_port).toBeUndefined();
      expect(result.data.pgvector_sslmode).toBeUndefined();
      expect(result.data.pgvector_index_type).toBeUndefined();
    }
  });

  const pg = {
    ...base,
    knowledge_type: 'pgvector',
    embedding_model: 'm',
    vector_dimension: 1536,
    pgvector_table_name: 'huf_knowledge_vectors',
  };

  it('requires host, database and user for External PostgreSQL', () => {
    const paths = issuePaths({ ...pg, pgvector_connection_mode: 'External PostgreSQL' });
    expect(paths).toEqual(
      expect.arrayContaining(['pgvector_host', 'pgvector_database', 'pgvector_user']),
    );
  });

  it('passes for Site PostgreSQL without a host', () => {
    expect(issuePaths({ ...pg, pgvector_connection_mode: 'Site PostgreSQL' })).toEqual([]);
  });

  it('rejects an invalid table name', () => {
    const result = knowledgeSourceFormSchema.safeParse({
      ...pg,
      pgvector_connection_mode: 'Site PostgreSQL',
      pgvector_table_name: '1bad-name',
    });
    expect(result.success).toBe(false);
    if (!result.success) {
      expect(result.error.issues.map((i) => i.message)).toContain(
        'Table name must be a valid PostgreSQL identifier',
      );
    }
  });

  it('errors when chunk_overlap >= chunk_size', () => {
    expect(issuePaths({ ...base, chunk_size: 100, chunk_overlap: 100 })).toContain('chunk_overlap');
  });
});
