/** Retrieval playground and Knowledge Overview endpoints. */
import { apiCall } from '@/lib/api';

const KS = 'huf.huf.doctype.knowledge_source.knowledge_source';
const OVERVIEW = 'huf.ai.knowledge.insights.overview';

export type SearchMode = 'keyword' | 'vector' | 'hybrid';

export interface PlaygroundParams {
  knowledgeSource: string;
  query: string;
  sources?: string[];
  topK: number;
  minScore?: number | null;
  mode?: SearchMode | null;
  documentFilter?: string;
  tokenBudget?: number;
}

export interface PlaygroundChunk {
  text: string;
  title?: string | null;
  score: number;
  chunk_id: string;
  source: string;
  metadata?: Record<string, unknown> | null;
  ref?: string | null;
  input_id?: string | null;
  input_title?: string | null;
  /** Other sources that returned the same passage (merged away). */
  also_in?: string[] | null;
}

export interface SourceStat {
  source: string;
  hits: number;
  skipped: string | null;
  latency_ms: number;
  mode_applied: SearchMode | null;
  mode_note: string | null;
}

export interface PlaygroundResponse {
  results: PlaygroundChunk[];
  excluded: PlaygroundChunk[];
  /** Sources whose search failed (as opposed to finding nothing); absent on older servers. */
  errors?: Array<{ source: string; reason: string }>;
  diagnostics: Array<{ source: string; status: string | null; reason: string }>;
  stats: {
    latency_ms: number;
    per_source: SourceStat[];
    dropped_by_min_score: number;
    dropped_by_filter: number;
    skip_labels: Record<string, string>;
    not_available: string;
  };
  modes: Record<string, SearchMode[]>;
  token_preview: {
    budget: number;
    used: number;
    estimated: boolean;
    segments: Array<{ rank: number; tokens: number; included: boolean; title?: string | null; text: string }>;
  } | null;
}

export function playgroundSearch(p: PlaygroundParams): Promise<PlaygroundResponse> {
  return apiCall<PlaygroundResponse>(`${KS}.test_search`, {
    knowledge_source: p.knowledgeSource,
    query: p.query,
    top_k: p.topK,
    mode: p.mode || undefined,
    min_score: p.minScore ?? undefined,
    sources: p.sources && p.sources.length ? JSON.stringify(p.sources) : undefined,
    document_filter: p.documentFilter || undefined,
    token_budget: p.tokenBudget || undefined,
    detailed: 1,
  });
}

export interface AttachedAgent {
  agent: string;
  label: string;
  max_chunks: number | null;
  min_score: number | null;
  search_mode: string | null;
  token_budget: number | null;
}

export function getAttachedAgents(knowledgeSource: string): Promise<AttachedAgent[]> {
  return apiCall<AttachedAgent[]>(`${KS}.get_attached_agents`, { knowledge_source: knowledgeSource }, { verb: 'GET' });
}

export function applySearchSettings(p: {
  agent: string;
  knowledgeSource: string;
  topK: number;
  minScore: number | null;
  mode: SearchMode | null;
}) {
  return apiCall(`${KS}.apply_search_settings`, {
    agent: p.agent,
    knowledge_source: p.knowledgeSource,
    top_k: p.topK,
    // Playground sends its whole variant: null means "clear" (empty string); omitted would leave the agent's value.
    min_score: p.minScore ?? '',
    mode: p.mode ?? '',
  });
}

// ---- Overview -------------------------------------------------------------

export interface Unavailable {
  available: false;
  reason: string;
}

export interface RetrievalSummary {
  searches: number;
  avg_top_score: number | null;
  zero_result_rate: number | null;
  low_score_rate: number | null;
  p95_latency_ms: number | null;
}

export interface OverviewData {
  days: number;
  health: {
    sources: number;
    working: number;
    not_working: number;
    indexing: number;
    paused: number;
    problems: Array<{ source: string; label: string; pill: string; reason: string }>;
  };
  ingestion: {
    counts: { running: number; failed: number };
    rows: Array<{ name: string; document: string; source: string; status: string; error: string | null }>;
  };
  retrieval:
    | Unavailable
    | {
        available: true;
        current: RetrievalSummary;
        prior: RetrievalSummary;
        series: Array<{ day: string; searches: number; avg_top_score: number | null; zero_result_rate: number | null }>;
        low_score_threshold: number;
      };
  usage:
    | Unavailable
    | {
        available: true;
        agents: Array<{ agent: string; searches: number; cost: number }>;
        total_searches: number;
        total_cost: number;
        cost_note: string;
      };
  missed:
    | Unavailable
    | { available: true; rows: Array<{ query: string; source: string; count: number; top_score: number | null }> };
  citations:
    | Unavailable
    | {
        available: true;
        runs: number;
        retrieved: number;
        cited: number;
        hit_rate: number | null;
        by_source: Array<{ source: string; retrieved: number; cited: number; hit_rate: number }>;
        never_cited: Array<{ source: string; title: string; retrieved: number }>;
      };
}

export function getOverview(days: number): Promise<OverviewData> {
  return apiCall<OverviewData>(`${OVERVIEW}.get_overview`, { days }, { verb: 'GET' });
}

export function retryFailedInputs(inputs?: string[]) {
  return apiCall<{ queued: string[]; failed: Array<{ name: string; error: string }> }>(
    `${OVERVIEW}.retry_failed_inputs`,
    inputs ? { inputs: JSON.stringify(inputs) } : { confirm_all: 1 },
  );
}
