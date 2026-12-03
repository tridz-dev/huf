import { call } from '@/lib/frappe-sdk';
import { handleFrappeError } from '@/lib/frappe-error';
import type { FlowVersionActionResult, FlowVersionDiff, FlowVersionSummary } from './flowVersion.types';

const BASE = 'huf.ai.flow.versions.api';

/** Newest first. */
export async function listFlowVersions(flowId: string, limit = 50, start = 0): Promise<FlowVersionSummary[]> {
  try {
    const result = await call.get(`${BASE}.list_flow_versions`, { flow_id: flowId, limit, start });
    return (result.message ?? []) as FlowVersionSummary[];
  } catch (error) {
    handleFrappeError(error, `Error loading the versions of flow ${flowId}`);
  }
}

/** Compare two versions; either side may be 'current' (the flow as saved now). */
export async function diffFlowVersions(flowId: string, from: number | 'current', to: number | 'current' = 'current'): Promise<FlowVersionDiff> {
  try {
    const result = await call.get(`${BASE}.diff_flow_versions`, { flow_id: flowId, from_version: from, to_version: to });
    return result.message as FlowVersionDiff;
  } catch (error) {
    handleFrappeError(error, `Error comparing versions of flow ${flowId}`);
  }
}

/** Publish an old version again (adds a NEW version; history is never rewritten). */
export async function rollbackFlowVersion(flowId: string, versionNumber: number, note?: string): Promise<FlowVersionActionResult> {
  try {
    const result = await call.post(`${BASE}.rollback_flow_version`, {
      flow_id: flowId,
      version_number: versionNumber,
      note: note?.trim() || undefined,
    });
    return result.message as FlowVersionActionResult;
  } catch (error) {
    handleFrappeError(error, `Error rolling back flow ${flowId}`);
  }
}

/** Copy an old version into the draft without publishing it. */
export async function restoreFlowVersionToDraft(flowId: string, versionNumber: number): Promise<FlowVersionActionResult> {
  try {
    const result = await call.post(`${BASE}.restore_flow_version_to_draft`, { flow_id: flowId, version_number: versionNumber });
    return result.message as FlowVersionActionResult;
  } catch (error) {
    handleFrappeError(error, `Error restoring flow ${flowId} to a draft`);
  }
}
