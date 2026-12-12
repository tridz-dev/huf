import { apiCall } from '@/lib/api';

const API = 'huf.ai.knowledge.api.metadata';

export type MetadataFieldType = 'string' | 'number' | 'date' | 'boolean' | 'enum';

export interface MetadataField {
  fieldname: string;
  label: string;
  type: MetadataFieldType;
  allowed_values: string[];
  operators: string[];
  source: 'manual' | 'extracted' | 'decision_tag';
  required: number;
  description: string;
}

export interface MetadataSchemaResult {
  source: string;
  enforce_schema: boolean;
  fields: MetadataField[];
  sample_values: Record<string, string[]>;
}

/** Keys the indexer owns; mirrors RESERVED_KEYS in metadata_schema.py. */
export const RESERVED_KEYS = [
  'input_id', 'input_type', 'source_title', 'chunk_index', 'page', 'page_end', 'page_offsets',
  'char_start', 'char_end', 'text', 'title', 'source', 'ref', 'score', 'id', 'name', 'embedding', 'vector',
];

export const FIELD_TYPES: MetadataFieldType[] = ['string', 'number', 'date', 'boolean', 'enum'];

const FIELDNAME = /^[A-Za-z][A-Za-z0-9_]{0,63}$/;

export function emptyField(): MetadataField {
  return { fieldname: '', label: '', type: 'string', allowed_values: [], operators: [], source: 'manual', required: 0, description: '' };
}

/** First problem with the draft schema, or null when it can be saved. */
export function validateSchemaDraft(fields: MetadataField[]): string | null {
  const seen = new Set<string>();
  for (const f of fields) {
    const name = f.fieldname.trim();
    if (!FIELDNAME.test(name)) return `"${name}" is not a valid field name. Use letters, digits and underscores, starting with a letter.`;
    if (RESERVED_KEYS.includes(name.toLowerCase())) return `"${name}" is reserved.`;
    if (seen.has(name.toLowerCase())) return `"${name}" is listed twice.`;
    seen.add(name.toLowerCase());
    if (f.type === 'enum' && f.allowed_values.filter(Boolean).length === 0) return `"${name}" needs at least one allowed value.`;
  }
  return null;
}

/** Textarea text (one value per line) to a clean list. */
export function parseAllowedValues(text: string): string[] {
  return Array.from(new Set(text.split('\n').map((v) => v.trim()).filter(Boolean)));
}

/** Parse the per-document metadata editor text. Returns an error string instead of throwing. */
export function parseMetadataText(text: string): { value?: Record<string, unknown>; error?: string } {
  if (!text.trim()) return { value: {} };
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch {
    return { error: 'Metadata must be valid JSON.' };
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return { error: 'Metadata must be a JSON object.' };
  const bad = Object.keys(parsed).filter((k) => RESERVED_KEYS.includes(k.toLowerCase()));
  if (bad.length) return { error: `Reserved key(s): ${bad.join(', ')}` };
  return { value: parsed as Record<string, unknown> };
}

export function describeMetadataSchema(source: string): Promise<MetadataSchemaResult> {
  return apiCall<MetadataSchemaResult>(`${API}.describe_schema`, { source }, { verb: 'GET' });
}

export function saveMetadataSchema(source: string, fields: MetadataField[], enforce: boolean): Promise<MetadataSchemaResult> {
  return apiCall<MetadataSchemaResult>(`${API}.save_schema`, { source, fields: JSON.stringify(fields), enforce_schema: enforce ? 1 : 0 }, { verb: 'POST' });
}

export function setInputMetadata(knowledgeInput: string, metadata: Record<string, unknown>) {
  return apiCall<{ name: string; metadata: Record<string, unknown> }>(`${API}.set_input_metadata`, { knowledge_input: knowledgeInput, metadata: JSON.stringify(metadata) }, { verb: 'POST' });
}
