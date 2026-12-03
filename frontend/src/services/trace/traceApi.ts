import { call } from '@/lib/frappe-sdk';

/** Server contract version this client understands (huf.ai.observability.assemble.SCHEMA_VERSION). */
export const SUPPORTED_TRACE_SCHEMA = 1;

export type TraceRunDoctype = 'Agent Run' | 'Agent Flow Run';

export interface TraceRef {
  doctype: string;
  name: string;
}

/** One node of the flat span list. Unreadable rows arrive as `{id, kind, redacted: true}` only. */
export interface TraceSpan {
  id: string;
  kind: string;
  parent_span_id?: string | null;
  redacted?: boolean;
  name?: string;
  status?: string | null;
  started_at?: string | null;
  ended_at?: string | null;
  duration_ms?: number | null;
  ref?: TraceRef;
  /** Redacted server payload; shown as-is, never enriched client side. */
  attrs?: Record<string, unknown>;
}

export interface TraceContract {
  schema_version: number;
  trace_id: string | null;
  legacy: boolean;
  truncated: boolean;
  total: number;
  root_id: string | null;
  focus_id: string | null;
  spans: TraceSpan[];
}

const isContract = (v: unknown): v is TraceContract =>
  !!v && typeof v === 'object' && Array.isArray((v as TraceContract).spans);

/**
 * Fetch the trace containing a run. Resolves to `null` (never throws) when the API is missing,
 * denied, or speaks a newer schema, so callers can fall back to the older views.
 */
export async function getTrace(runName: string, runDoctype: TraceRunDoctype = 'Agent Run'): Promise<TraceContract | null> {
  if (!runName) return null;
  try {
    const res = await call.get('huf.ai.observability.api.get_trace', { run_name: runName, run_doctype: runDoctype });
    const message = (res as { message?: unknown })?.message ?? res;
    if (!isContract(message)) return null;
    if (message.schema_version > SUPPORTED_TRACE_SCHEMA) return null;
    return message;
  } catch {
    return null;
  }
}
