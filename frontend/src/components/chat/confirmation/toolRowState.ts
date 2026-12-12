import type { MessageType } from '../types';
import { parseConfirmationRequest, type ToolConfirmation } from '@/services/toolConfirmation/toolConfirmationApi';
import { isCancelledConfirmation } from './ToolConfirmationCard';
import { applyResolution, parseConfirmationResult, type ConfirmationResolution } from './confirmationResult';

export type MessageTool = NonNullable<MessageType['tools']>[number];
export type ToolGroupItem = { kind: 'tool'; tool: MessageTool };
export type ProcedureGroupItem = { kind: 'procedure'; procedureRunId: string; tools: MessageTool[] };

/**
 * Per-call display status for a message's tool rows, folding in confirm-before-send state
 * (pending / denied / cancelled / recorded outcomes). `parkedCallIds` are calls awaiting approval.
 */
export function deriveToolRows(
    tools: MessageTool[],
    confirmationOverrides: Record<string, ToolConfirmation> | undefined,
    confirmationResolutions: Record<string, ConfirmationResolution> | undefined,
): { rowTools: MessageTool[]; parkedCallIds: Set<string> } {
    // A call parked behind a confirm-before-send card reports "Completed" (the model got a confirmation
    // request and moved on) but nothing has run: show it as awaiting approval, with no row buttons
    // because the card below carries Allow/Deny.
    // A confirmation belongs to one call: match on its tool_call_id (legacy rows without one fall back to the
    // tool name), so a denied call never relabels other successful calls of the same tool.
    // After a reload only pending approvals are fetched, so also derive cancelled ones from the persisted rows:
    // a cancelled `confirmation_result` (or a request whose recorded outcome is cancelled) names its call.
    const persistedCancelled: ToolConfirmation[] = [];
    (tools).forEach((t) => {
        const res = parseConfirmationResult(t.result);
        const req = parseConfirmationRequest(t.result);
        const base = req ?? (res ? { type: 'confirmation_request' as const, id: res.id, tool: t.name, state: res.state, reason: res.reason, summary: { action: null, recipient_count: null, template: null, channel: null, sample: null }, expires_at: null } : null);
        if (!base) return;
        const c = applyResolution({ ...base, tool_call_id: t.tool_call_id || base.tool_call_id }, res ?? confirmationResolutions?.[base.id]);
        if (isCancelledConfirmation(c) && !(confirmationOverrides && confirmationOverrides[c.id])) persistedCancelled.push(c);
    });
    const confirmations = [...Object.values(confirmationOverrides ?? {}), ...persistedCancelled];
    // History rows of older reloads carry a made-up `temp-` id: a confirmation's real id can never equal it, so
    // those rows match by tool name like legacy id-less confirmations.
    const isTempId = (id: string) => id.startsWith('temp-');
    const matchesCall = (c: ToolConfirmation, tool: { name: string; tool_call_id: string }) =>
        c.tool_call_id && !isTempId(tool.tool_call_id) ? c.tool_call_id === tool.tool_call_id : c.tool === tool.name || c.tool_call_id === tool.tool_call_id;
    const hasConfirmation = (tool: { name: string; tool_call_id: string }, state: string) =>
        confirmations.some((c) => c.state === state && matchesCall(c, tool));
    // Cancelled confirmations match by tool_call_id. A legacy one without an id claims at most one call of its
    // tool, and only a failed one (cancel fails the parked call), never a call that completed.
    const cancelledConfirmations = confirmations.filter(isCancelledConfirmation);
    const cancelledCallIds = new Set(cancelledConfirmations.map((c) => c.tool_call_id).filter(Boolean));
    const nameOnlyCancelledCallIds = new Set<string>();
    cancelledConfirmations.forEach((c) => {
        const claimsTemp = !!c.tool_call_id && !(tools).some((t) => t.tool_call_id === c.tool_call_id);
        if (c.tool_call_id && !claimsTemp) return;
        const match = (tools).find(
            (t) => t.name === c.tool && (claimsTemp ? isTempId(t.tool_call_id) : t.status === 'output-error') && !cancelledCallIds.has(t.tool_call_id) && !nameOnlyCancelledCallIds.has(t.tool_call_id)
        );
        if (match) nameOnlyCancelledCallIds.add(match.tool_call_id);
    });
    const parkedCallIds = new Set<string>();
    // The history row of a parked call stays "Awaiting Approval" for good (only the follow-up row records the
    // outcome), so after a reload the recorded outcome - keyed by the model's call id - decides the chip.
    const outcomeByCall: Record<string, ConfirmationResolution> = {};
    Object.values(confirmationResolutions ?? {}).forEach((r) => { if (r.toolCallId) outcomeByCall[r.toolCallId] = r; });
    const rowTools = (tools).map((tool) => {
        const outcome = outcomeByCall[tool.tool_call_id];
        if (outcome && tool.status !== 'output-denied' && tool.status !== 'output-cancelled') {
            if (isCancelledConfirmation(outcome)) return { ...tool, status: 'output-cancelled' as const };
            if (outcome.state === 'denied') return { ...tool, status: 'output-denied' as const };
            if (outcome.state === 'executed') return { ...tool, status: 'output-available' as const };
            if (outcome.state === 'failed') return { ...tool, status: 'output-error' as const };
        }
        if ((tool.status === 'output-available' || tool.status === 'input-available') && hasConfirmation(tool, 'pending')) {
            parkedCallIds.add(tool.tool_call_id);
            return { ...tool, status: 'approval-requested' as const };
        }
        const settled = tool.status === 'output-available' || tool.status === 'output-error';
        // Cancel fails the parked call server-side (chip would read failed + Retry): show cancelled, no Retry.
        const cancelled = cancelledCallIds.has(tool.tool_call_id) || nameOnlyCancelledCallIds.has(tool.tool_call_id);
        if (settled && cancelled) {
            return { ...tool, status: 'output-cancelled' as const };
        }
        if (settled && hasConfirmation(tool, 'denied') && !hasConfirmation(tool, 'pending')) {
            return { ...tool, status: 'output-denied' as const };
        }
        return tool;
    });
    return { rowTools, parkedCallIds };
}

/** Collapse the tool calls of one procedure execution into a single group; the rest stay loose. */
export function groupToolRows(
    rowTools: MessageTool[],
    procedureRunByToolCallId: Record<string, string>,
): { looseTools: MessageTool[]; procedureGroups: ProcedureGroupItem[] } {
    const toolGroups: (ToolGroupItem | ProcedureGroupItem)[] = [];
    rowTools.forEach((tool) => {
        const procedureRunId = procedureRunByToolCallId[tool.tool_call_id];
        if (procedureRunId) {
            const existing = toolGroups.find(
                (group): group is ProcedureGroupItem => group.kind === 'procedure' && group.procedureRunId === procedureRunId
            );
            if (existing) existing.tools.push(tool);
            else toolGroups.push({ kind: 'procedure', procedureRunId, tools: [tool] });
        } else {
            toolGroups.push({ kind: 'tool', tool });
        }
    });
    return {
        looseTools: toolGroups.filter((g): g is ToolGroupItem => g.kind === 'tool').map((g) => g.tool),
        procedureGroups: toolGroups.filter((g): g is ProcedureGroupItem => g.kind === 'procedure'),
    };
}
