import { call, db } from '@/lib/frappe-sdk';

const BASE = 'huf.ai.openapi_import.api';

export type OpenApiKind = 'read' | 'write' | 'destructive';
export type OpenApiSourceType = 'URL' | 'Upload' | 'Paste';

export interface OpenApiOperation {
  operation_id: string;
  method: string;
  path: string;
  summary?: string;
  tags?: string[];
  deprecated?: boolean;
  classification: OpenApiKind;
  reasons: string[];
  unsupported: string[];
}

export interface OpenApiPreview {
  spec_hash: string;
  spec_version: string;
  title: string;
  servers: string[];
  operations: OpenApiOperation[];
  warnings: string[];
}

export interface OpenApiSourceInput {
  source_type: OpenApiSourceType;
  spec_text?: string;
  source_url?: string;
}

export interface OpenApiBreakingChange {
  operation_id: string;
  category?: string;
  breaking?: boolean;
  message?: string;
  [key: string]: unknown;
}

export interface OpenApiCommitResult {
  import: string;
  status: 'Imported' | 'Update Pending';
  spec_hash: string;
  tools: { operation_id: string; tool: string; kind: OpenApiKind; created: boolean }[];
  skipped: { operation_id: string; reason: string }[];
  warnings: string[];
  breaking_changes: OpenApiBreakingChange[];
  affected?: { tool: string; agents: string[] }[];
}

export interface OpenApiCommitInput extends OpenApiSourceInput {
  selected_operation_ids: string[];
  base_url: string;
  auth_profile?: string;
  overrides?: Record<string, OpenApiKind>;
  expected_spec_hash?: string;
  import_name?: string;
  acknowledge_breaking?: 0 | 1;
}

async function post<T>(method: string, args: Record<string, unknown>): Promise<T> {
  const result = await call.post(`${BASE}.${method}`, args);
  return (result?.message ?? result) as T;
}

export function previewOpenApi(
  input: OpenApiSourceInput,
  overrides: Record<string, OpenApiKind> = {},
): Promise<OpenApiPreview> {
  return post('preview', { ...input, overrides });
}

export function commitOpenApi(input: OpenApiCommitInput): Promise<OpenApiCommitResult> {
  return post('commit', { ...input });
}

export function testOpenApiOperation(tool: string, confirm = false) {
  return post<{ success?: boolean; error?: string; denied?: boolean }>('test_operation', {
    tool,
    confirm: confirm ? 1 : 0,
  });
}

export async function listAuthProfiles(): Promise<{ name: string; base_url_origin?: string }[]> {
  try {
    return (await db.getDocList('HTTP Auth Profile', {
      fields: ['name', 'base_url_origin'],
      limit: 100,
    })) as { name: string; base_url_origin?: string }[];
  } catch {
    return [];
  }
}
