import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';

const root = resolve(__dirname, '../../../../..');
const doctype = JSON.parse(readFileSync(resolve(root, 'huf/huf/doctype/knowledge_source/knowledge_source.json'), 'utf8')) as { fields: Array<{ fieldname: string; fieldtype: string }> };
const types = readFileSync(resolve(__dirname, '../../../types/knowledge.types.ts'), 'utf8');
const fieldNames = new Set(doctype.fields.map((f) => f.fieldname));
const STANDARD = new Set(['name', 'owner', 'creation', 'modified', 'modified_by', 'docstatus', 'idx', 'doctype']);

function interfaceKeys(src: string, name: string): string[] {
  const start = src.indexOf(`export interface ${name}`);
  const body = src.slice(start, src.indexOf('\n}', start));
  return [...body.matchAll(/^\s+(\w+)\??:/gm)].map((m) => m[1]);
}

describe('Knowledge Source doctype <-> KnowledgeSourceDoc', () => {
  it('every field the TS type declares exists in the doctype JSON', () => {
    const missing = interfaceKeys(types, 'KnowledgeSourceDoc').filter((k) => !STANDARD.has(k) && !fieldNames.has(k));
    expect(missing).toEqual([]);
  });

  it('field names the frontend reads from the source doc exist in the doctype JSON', () => {
    // search_note and embedding_dimensions are not used anywhere on this branch; vector_dimension is the live field.
    // (lane L14 adds embedding_dimensions: when it merges, add it here.)
    for (const f of ['vector_dimension', 'embedding_model', 'embedding_provider', 'total_chunks', 'error_message', 'knowledge_type']) expect(fieldNames.has(f), f).toBe(true);
  });
});
