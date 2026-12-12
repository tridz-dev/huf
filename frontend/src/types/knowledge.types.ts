export type KnowledgeType =
	| 'sqlite_fts'
	| 'sqlite_vec'
	| 'sqlite_hybrid'
	| 'chroma'
	| 'pgvector'
	| 'redis'
	| 'zvec'
	| 'weaviate'
	| 'faiss'
	| 'pinecone';

export type ChromaMode = 'File' | 'Server';
export type KnowledgeScope = 'Site' | 'Workspace' | 'Agent' | 'Global';
export type KnowledgeSourceStatus = 'Pending' | 'Indexing' | 'Ready' | 'Error' | 'Rebuilding';
export type KnowledgeStorageMode = 'Frappe File';

export type KnowledgeInputType = 'File' | 'Text' | 'URL';
export type KnowledgeInputStatus = 'Pending' | 'Processing' | 'Indexed' | 'Error' | 'Skipped';

/**
 * Knowledge Source document from Frappe
 * Based on the Knowledge Source doctype schema
 */
export interface KnowledgeSourceDoc {
	// Standard Frappe fields
	name: string;
	owner: string;
	creation: string;
	modified: string;
	modified_by: string;
	docstatus: number;
	idx: number;
	doctype: 'Knowledge Source';

	// Configuration
	source_name: string;
	description?: string | null;
	knowledge_type: KnowledgeType;
	scope: KnowledgeScope;

	// Knowledge Ingestion Decision
	ingestion_decision_policy?: string | null;
	ingestion_decision_mode?: 'Off' | 'Shadow' | 'Enforce' | null;
	ingestion_tag_field?: string | null;

	// Vector settings (sqlite_vec, chroma, pgvector, redis, and zvec)

	embedding_model?: string | null;
	vector_dimension?: number | null;
	embedding_dimensions?: number | null;
	/** Read-only note about how search runs (e.g. exact scan on large embeddings). */
	search_note?: string | null;
	embedding_provider?: string | null;

	// Chroma connection settings (chroma only)
	chroma_mode?: ChromaMode | null;
	chroma_host?: string | null;
	chroma_port?: number | null;
	chroma_ssl?: number | null;

	// PGVector connection settings (pgvector only)
	pgvector_connection_mode?: 'External PostgreSQL' | 'Site PostgreSQL' | null;
	pgvector_table_name?: string | null;
	pgvector_distance_metric?: 'cosine' | 'l2' | 'inner_product' | null;
	pgvector_host?: string | null;
	pgvector_port?: number | null;
	pgvector_database?: string | null;
	pgvector_user?: string | null;
	pgvector_password?: string | null;
	pgvector_sslmode?: 'prefer' | 'require' | 'disable' | 'allow' | 'verify-ca' | 'verify-full' | null;
	pgvector_index_type?: 'none' | 'hnsw' | 'ivfflat' | null;

	// Backend-specific advanced config (JSON string from Code field)
	advanced_config?: string | null;

	// Storage
	storage_mode: KnowledgeStorageMode;
	sqlite_file?: string | null;
	sqlite_file_path?: string | null;

	// Chunking
	chunk_size: number;
	chunk_overlap: number;

	// Status (all read-only)
	status: KnowledgeSourceStatus;
	last_indexed_at?: string | null;
	total_chunks: number;
	total_inputs: number;
	index_size_bytes: number;
	embedding_tokens?: number | null;
	embedding_cost?: number | null;
	error_message?: string | null;

	disabled: number; // 0 or 1
}

/**
 * Knowledge Input document from Frappe
 * Based on the Knowledge Input doctype schema
 */
export interface KnowledgeInputDoc {
	// Standard Frappe fields
	name: string;
	owner: string;
	creation: string;
	modified: string;
	modified_by: string;
	docstatus: number;
	idx: number;
	doctype: 'Knowledge Input';

	// Core fields
	knowledge_source: string;
	ingestion?: string | null;
	skip_reason?: string | null;
	external_key?: string | null;
	input_type: KnowledgeInputType;

	// Type-specific fields
	file?: string | null;
	file_name?: string | null;
	file_type?: string | null;
	text?: string | null;
	title?: string | null;
	url?: string | null;

	// Status (all read-only)
	status: KnowledgeInputStatus;
	source_hash?: string | null;
	chunks_created: number;
	character_count: number;
	processed_at?: string | null;
	metadata_json?: string | null;
	error_message?: string | null;
}
