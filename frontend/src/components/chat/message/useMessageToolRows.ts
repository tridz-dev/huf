import { useNavigate } from 'react-router-dom';
import type { ExtendedToolState } from '../../ai-elements/types';
import type { ToolGroupCall } from '@/components/ai-elements/tool';
import { useProcedureRunLookup } from '../useProcedureRunLookup';
import { useProcedureRunSummaries } from '../useProcedureRunSummaries';
import { approvalStateOf } from '../confirmation/confirmationHistory';
import { deriveToolRows, groupToolRows } from '../confirmation/toolRowState';
import type { ConfirmationResolution } from '../confirmation/confirmationResult';
import type { MessageType } from '../types';

type MessageTool = NonNullable<MessageType['tools']>[number];

interface Args {
    message: MessageType;
    showToolExecutionDetails: boolean;
    confirmationOverrides?: Parameters<typeof approvalStateOf>[1];
    confirmationResolutions?: Record<string, ConfirmationResolution>;
}

/** Tool-row state, procedure-run folding and grouping for one chat message. */
export function useMessageToolRows({ message, showToolExecutionDetails, confirmationOverrides, confirmationResolutions }: Args) {
    // Approvals are decided on the ToolConfirmationCard (huf.ai.tool_confirmation.decide);
    // a tool row only reports that it is awaiting one.
    const toolState = (tool: MessageTool): ExtendedToolState => {
        // deriveToolRows already settled cancelled / denied outcomes (recorded or resolved); keep them.
        if (tool.status === 'output-cancelled' || tool.status === 'output-denied') return tool.status;
        const approval = approvalStateOf(tool.result, confirmationOverrides ?? {});
        if (approval === 'pending') return 'approval-requested';
        if (approval === 'denied') return 'output-denied';
        return tool.status;
    };

    // T-51 / D8: tool calls whose `Agent Tool Call` record carries the same
    // `agent_procedure_run` came from one deterministic procedure execution,
    // so they collapse into a single `ProcedureRunRow` instead of N `Tool`
    // rows — the atomic calls are still all rendered, just folded, when the
    // row is expanded (invariant I5).
    const navigate = useNavigate();
    const toolCallIds = message.tools?.map((tool) => tool.tool_call_id) ?? [];
    const resolvedProcedureRuns = useProcedureRunLookup(
        showToolExecutionDetails && (message.tools?.length ?? 0) > 0 ? toolCallIds : []
    );
    const procedureRunByToolCallId: Record<string, string> = { ...resolvedProcedureRuns };
    message.tools?.forEach((tool) => {
        if (tool.agentProcedureRun) procedureRunByToolCallId[tool.tool_call_id] = tool.agentProcedureRun;
    });
    const distinctProcedureRunIds = Array.from(new Set(Object.values(procedureRunByToolCallId)));
    const procedureRunSummaries = useProcedureRunSummaries(distinctProcedureRunIds);

    const { rowTools, parkedCallIds } = deriveToolRows(message.tools ?? [], confirmationOverrides, confirmationResolutions);
    const { looseTools, procedureGroups } = groupToolRows(rowTools, procedureRunByToolCallId);

    const toToolGroupCall = (tool: MessageTool): ToolGroupCall => ({
        callId: parkedCallIds.has(tool.tool_call_id) ? undefined : tool.tool_call_id,
        name: tool.name,
        state: toolState(tool),
        input: tool.parameters,
        output: tool.result,
        errorText: tool.error,
        durationMs: tool.durationMs,
    });

    // Click-through to the graph viewer (D8): most runs execute an Agent Procedure
    // (this row only renders for procedure-backed runs), so route to the Procedure
    // detail page, which now exists. Fall back to the Flow canvas only if a run
    // somehow carries a source Flow id but no procedure id.
    const openProcedureGraph = (procedureRunId: string) => {
        const summary = procedureRunSummaries[procedureRunId];
        if (summary?.procedureId) {
            navigate(`/procedures/${encodeURIComponent(summary.procedureId)}`);
        } else {
            navigate(`/flows/${encodeURIComponent(procedureRunId)}`);
        }
    };

    return { toolState, toToolGroupCall, openProcedureGraph, procedureRunSummaries, looseTools, procedureGroups };
}
