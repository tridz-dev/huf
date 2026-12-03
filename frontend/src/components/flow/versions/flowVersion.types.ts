/** Shapes returned by `huf.ai.flow.versions.api` (the flow publication history). */
export interface FlowVersionSummary {
  name: string;
  flow: string;
  version_number: number;
  source?: string | null;
  rolled_back_from?: number | null;
  fingerprint?: string | null;
  node_count?: number | null;
  published_by?: string | null;
  published_at?: string | null;
  note?: string | null;
}

export interface FlowVersionDiff {
  flow_id: string;
  from: number | 'current';
  to: number | 'current';
  identical: boolean;
  added: Array<{ id: string; type?: string | null }>;
  removed: Array<{ id: string; type?: string | null }>;
  changed: Array<{ id: string; type_before?: string | null; type_after?: string | null; fields: string[] }>;
  meta_changed: string[];
  summary: { added: number; removed: number; changed: number; meta: number };
}

export interface FlowVersionActionResult {
  flow_id: string;
  status: string;
  rolled_back_from?: number;
  restored_from?: number;
  version_number?: number;
}
