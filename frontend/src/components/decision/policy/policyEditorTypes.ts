// Types and option lists shared by the decision policy editor.

export const PURPOSE_OPTIONS = [
  'Generic',
  'Flow Routing',
  'Model Routing',
  'Agent Routing',
  'Tool Selection',
  'Skill Selection',
  'Procedure Selection',
  'RAG Filtering',
  'Context Relevance',
  'Input Guardrail',
  'Output Guardrail',
  'Output Verification',
];


export interface DecisionPolicyDoc {
  name: string;
  policy_name?: string;
  purpose?: string;
  default_model?: string;
  description?: string;
  enabled?: 0 | 1;
  current_version?: string;
  definition_json?: string;
  fingerprint?: string;
  allow_api_access?: 0 | 1;
  max_candidates?: number;
}

export interface PolicyVersionRow {
  name: string;
  version_number: number;
  status: 'Draft' | 'Published' | 'Retired';
  published_at?: string;
}
