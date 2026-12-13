import { call } from '@/lib/frappe-sdk';
import { handleFrappeError } from '@/lib/frappe-error';

/** One step of a test run that still has a variable snapshot. */
export interface DebugStep {
  seq: number;
  node_id: string;
  bytes: number;
  truncated: boolean;
}

/** The redacted variables a test run had before a step ran. */
export interface DebugSnapshot extends DebugStep {
  variables: Record<string, unknown>;
  cut?: boolean;
  note?: string;
}

const PREFIX = 'huf.ai.flow.api.';

export async function getDebugSteps(flowRunId: string): Promise<DebugStep[]> {
  try {
    const result = await call.post(`${PREFIX}get_debug_steps`, { flow_run_id: flowRunId });
    return (result.message as DebugStep[]) ?? [];
  } catch (error) {
    handleFrappeError(error, 'Error loading debug steps');
  }
}

export async function getDebugSnapshot(flowRunId: string, nodeId: string, seq?: number): Promise<DebugSnapshot> {
  try {
    const result = await call.post(`${PREFIX}get_debug_snapshot`, { flow_run_id: flowRunId, node_id: nodeId, ...(seq == null ? {} : { seq }) });
    return result.message as DebugSnapshot;
  } catch (error) {
    handleFrappeError(error, 'Error loading variables');
  }
}

export async function getBreakpoints(flowId: string): Promise<string[]> {
  try {
    const result = await call.post(`${PREFIX}get_breakpoints`, { flow_id: flowId });
    return (result.message as string[]) ?? [];
  } catch (error) {
    handleFrappeError(error, 'Error loading breakpoints');
  }
}

export async function setBreakpoint(flowId: string, nodeId: string, enable: boolean): Promise<string[]> {
  try {
    const result = await call.post(`${PREFIX}set_breakpoint`, { flow_id: flowId, node_id: nodeId, enable: enable ? 1 : 0 });
    return (result.message as string[]) ?? [];
  } catch (error) {
    handleFrappeError(error, 'Error changing breakpoint');
  }
}

export async function continueFromBreakpoint(flowRunId: string): Promise<{ continued: boolean }> {
  try {
    const result = await call.post(`${PREFIX}continue_from_breakpoint`, { flow_run_id: flowRunId });
    return result.message as { continued: boolean };
  } catch (error) {
    handleFrappeError(error, 'Error continuing the run');
  }
}

export async function rewindRun(flowRunId: string, nodeId: string): Promise<{ rewound_to: string }> {
  try {
    const result = await call.post(`${PREFIX}rewind_run`, { flow_run_id: flowRunId, node_id: nodeId });
    return result.message as { rewound_to: string };
  } catch (error) {
    handleFrappeError(error, 'Error rewinding the run');
  }
}

/** Edited variables and mock step outputs for a fork. Values shown as hidden placeholders are refused by the server. */
export interface DebugOverrides {
  input?: Record<string, unknown>;
  vars?: Record<string, unknown>;
  /** Mock outputs pinned per step id. */
  steps?: Record<string, unknown>;
}

export async function forkRunWithOverrides(
  flowRunId: string,
  nodeId: string,
  overrides: DebugOverrides,
  seq?: number,
): Promise<{ flow_run_id: string; forked_from: string; start_node_id: string }> {
  try {
    const result = await call.post(`${PREFIX}fork_run_with_overrides`, {
      flow_run_id: flowRunId,
      node_id: nodeId,
      overrides_json: JSON.stringify(overrides),
      ...(seq == null ? {} : { seq }),
    });
    return result.message as { flow_run_id: string; forked_from: string; start_node_id: string };
  } catch (error) {
    handleFrappeError(error, 'Error starting the changed run');
  }
}
