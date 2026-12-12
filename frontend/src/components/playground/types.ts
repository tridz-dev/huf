import type { EvaluateRunResult } from '@/services/consoleApi';

export type PlaygroundMode = 'playground' | 'compare' | 'decision';

const PLAYGROUND_MODES: readonly PlaygroundMode[] = ['playground', 'compare', 'decision'];

/** The tab named by `?mode=` (the "Run in Playground" link uses `decision`); anything else opens the default tab. */
export function playgroundModeFromSearch(search: URLSearchParams | string): PlaygroundMode {
  const params = typeof search === 'string' ? new URLSearchParams(search) : search;
  const requested = params.get('mode');
  return PLAYGROUND_MODES.find((mode) => mode === requested) ?? 'playground';
}

/**
 * One bench configuration. Temperature / max tokens are kept as raw input
 * strings ('' = unset) so the numeric fields stay controlled without
 * fighting partial input like "0.".
 */
export interface PlaygroundConfig {
  agentName: string;
  provider: string;
  model: string;
  prompt: string;
  evaluationCriteria: string;
  temperature: string;
  maxTokens: string;
}

export function emptyPlaygroundConfig(): PlaygroundConfig {
  return {
    agentName: '',
    provider: '',
    model: '',
    prompt: '',
    evaluationCriteria: '',
    temperature: '',
    maxTokens: '',
  };
}

/** Normalized outcome of a single run (agent or direct). */
export interface RunOutcome {
  success: boolean;
  response?: string;
  error?: string;
  latencyMs?: number;
  inputTokens?: number;
  outputTokens?: number;
  cost?: number;
  costSource?: string | null;
  costStatus?: string | null;
  model?: string;
  agentRunId?: string;
}

/** Live state of one prompt/response slot. */
export interface SlotState {
  running: boolean;
  generating: boolean;
  evaluating: boolean;
  result: RunOutcome | null;
  evaluation: EvaluateRunResult | null;
}

export const IDLE_SLOT: SlotState = {
  running: false,
  generating: false,
  evaluating: false,
  result: null,
  evaluation: null,
};
