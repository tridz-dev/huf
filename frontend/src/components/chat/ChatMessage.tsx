import { Fragment, type ReactNode } from 'react';
import { isCancelledConfirmation } from './confirmation/ToolConfirmationCard';
import { KNOWLEDGE_SEARCH_TOOL, toolTitle } from './stream/streamTools';
import { renderDecisionResult } from './decision/DecisionToolCard';
import { useNavigate } from 'react-router-dom';
import { BrainIcon, ChevronDownIcon } from 'lucide-react';
import { toast } from 'sonner';
import { cn } from "@/lib/utils";
import { Message, MessageContent } from '@/components/ai-elements/message';
import { Tool, ToolHeader, ToolContent, ToolInput, ToolOutput, ToolGroup, ProcedureRunRow, type ToolGroupCall } from '@/components/ai-elements/tool';
import { useProcedureRunLookup } from './useProcedureRunLookup';
import { useProcedureRunSummaries } from './useProcedureRunSummaries';
import { Reasoning, ReasoningTrigger, ReasoningContent } from '@/components/ai-elements/reasoning';
import { Shimmer } from '@/components/ai-elements/shimmer';
import type { ToolUIPart } from 'ai';
import { HubAskUser, splitAskUserBlocks } from '../hub/HubAskUser';
import { MessageActions } from './MessageActions';
import { SourcesFooter } from '@/components/knowledge/run/SourcesFooter';
import { useRunKnowledge } from '@/lib/knowledge/useRunKnowledge';
import { isInternalKnowledgeTool } from '@/lib/knowledge/toolGroupSummary';
import { ProposeProcedureAction } from './ProposeProcedureAction';
import { MessageLoadingState } from './MessageLoadingState';
import { StoppingIndicator } from './composer/StoppingIndicator';
import { ChatErrorCard } from './ChatErrorCard';
import { SubscriptionAuthCard } from './realtime/SubscriptionAuthCard';
import { CopyButton } from './CopyButton';
import { Image } from '@/components/ai-elements/image';
import { Video } from '@/components/ai-elements/video';
import { Skeleton } from '@/components/ui/skeleton';
import type { MessageType } from './types';
import { renderFlowBuilderResult, renderToolResultCard } from './flow-builder-cards';
import { parseConfirmationRequest, type ToolConfirmation } from '@/services/toolConfirmation/toolConfirmationApi';
import { isConfirmationResult, parseConfirmationResult, applyResolution, type ConfirmationResolution } from './confirmation/confirmationResult';
import { MessageContentWithArtifacts } from './MessageContentWithArtifacts';
import { ChatAttachmentCard } from './ChatAttachmentCard';
import {
	AudioPlayer,
	AudioPlayerElement,
	AudioPlayerControlBar,
	AudioPlayerPlayButton,
	AudioPlayerTimeDisplay,
	AudioPlayerTimeRange,
	AudioPlayerDurationDisplay,
	AudioPlayerMuteButton,
	AudioPlayerVolumeRange,
} from '@/components/ai-elements/audio-player';
import type { LoadingType } from './ChatInput';
import { MemoryContextBadge } from '../memory/MemoryContextBadge';

const frappeUrl = import.meta.env.VITE_FRAPPE_URL || window.location.origin;

function resolveAudioSrc(src: string): string {
	if (src.startsWith('http://') || src.startsWith('https://')) return src;
	return `${frappeUrl}${src.startsWith('/') ? '' : '/'}${src}`;
}

function resolveVideoSrc(src: string): string {
	if (src.startsWith('http://') || src.startsWith('https://') || src.startsWith('data:') || src.startsWith('blob:')) return src;
	return `${frappeUrl}${src.startsWith('/') ? '' : '/'}${src}`;
}

interface ChatMessageProps {
    message: MessageType;
    /** Model name shown in the assistant action row, e.g. "gpt-4-turbo". */
    agentModel?: string;
    showToolExecutionDetails?: boolean;
    status: 'submitted' | 'streaming' | 'ready' | 'error';
    loadingType?: LoadingType;
    onFeedback: (feedback: 'Thumbs Up' | 'Thumbs Down', options?: { agentMessageId?: string; comments?: string }) => void;
    scrollToBottomAfterPaint: (instant?: boolean) => void;
    /** Content of the user turn that produced this assistant message, if known. */
    precedingUserMessage?: string;
    /** Re-runs a prior user turn (regenerate / retry). Appends a new turn rather than mutating history. */
    onRegenerate?: (userContent: string) => void;
    /** Sends text as a new user message — wired to the ask-user "answer" buttons. */
    onSendText?: (text: string) => void;
    /** Latest known confirmation states (realtime / decide results) keyed by confirmation id. */
    confirmationOverrides?: Record<string, ToolConfirmation>;
    /** Recorded outcomes (`confirmation_result`) keyed by confirmation id: resolved cards never show live buttons. */
    confirmationResolutions?: Record<string, ConfirmationResolution>;
    onConfirmationUpdated?: (confirmation: ToolConfirmation) => void;
    onConfirmationDecided?: (confirmation: ToolConfirmation) => void;
}

export function ChatMessage({
    message,
    showToolExecutionDetails = true,
    status,
    loadingType = 'default',
    onFeedback,
    scrollToBottomAfterPaint,
    precedingUserMessage,
    onRegenerate,
    onSendText,
    confirmationOverrides,
    confirmationResolutions,
    onConfirmationUpdated,
    onConfirmationDecided,
}: ChatMessageProps) {
    const isUser = message.from === 'user';
    const isAssistant = message.from === 'assistant';
    const isEmpty = !message.versions[0]?.content || message.versions[0].content.trim() === '';
    const runId = message.agentRunId || (
        message.key.startsWith('AR-') || message.key.startsWith('run-') ? message.key : undefined
    );

    const isBusy = status === 'submitted' || status === 'streaming';
    const runDone = isAssistant && !!runId && message.runStatus !== 'Started' && message.runStatus !== 'Queued';
    const { data: runKnowledge, settled: knowledgeSettled } = useRunKnowledge(runDone ? runId : undefined);
    // Hide raw [n] markers only while citations may still arrive; once the load settles (even empty or failed) show the text as is.
    const citationsPending = !!message.tools?.some((t) => t.name === KNOWLEDGE_SEARCH_TOOL) && (runDone ? !knowledgeSettled : isBusy);
    const handleRegenerate = precedingUserMessage && onRegenerate
        ? () => onRegenerate(precedingUserMessage)
        : undefined;

    // N06 confirm-before-send approvals are handled by ToolConfirmationCard
    // (huf.ai.tool_confirmation.decide). Generic tool-call Allow/Deny below has
    // no backend endpoint; it stays a UI-only stub for non-N06 tool states.
    const handleToolCallApprove = (toolCallId: string) => {
        console.warn('tool-call approval API not yet implemented', { toolCallId });
        toast.info("Approving tool calls isn't wired up yet.");
    };

    const handleToolCallDeny = (toolCallId: string) => {
        console.warn('tool-call approval API not yet implemented', { toolCallId });
        toast.info("Denying tool calls isn't wired up yet.");
    };

    const isStopping = !!message.stopping && !message.error && message.runStatus !== 'Success';
    const showLoading = isAssistant && !message.error && !isStopping && (
        ((status === 'submitted' || status === 'streaming') && isEmpty) ||
        message.runStatus === 'Queued' ||
        message.runStatus === 'Started'
    );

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

    type ToolGroupItem = { kind: 'tool'; tool: NonNullable<MessageType['tools']>[number] };
    type ProcedureGroupItem = { kind: 'procedure'; procedureRunId: string; tools: NonNullable<MessageType['tools']> };
    const toolGroups: (ToolGroupItem | ProcedureGroupItem)[] = [];
    // A call parked behind a confirm-before-send card reports "Completed" (the model got a confirmation
    // request and moved on) but nothing has run: show it as awaiting approval, with no row buttons
    // because the card below carries Allow/Deny.
    // A confirmation belongs to one call: match on its tool_call_id (legacy rows without one fall back to the
    // tool name), so a denied call never relabels other successful calls of the same tool.
    // After a reload only pending approvals are fetched, so also derive cancelled ones from the persisted rows:
    // a cancelled `confirmation_result` (or a request whose recorded outcome is cancelled) names its call.
    const persistedCancelled: ToolConfirmation[] = [];
    (message.tools ?? []).forEach((t) => {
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
        const claimsTemp = !!c.tool_call_id && !(message.tools ?? []).some((t) => t.tool_call_id === c.tool_call_id);
        if (c.tool_call_id && !claimsTemp) return;
        const match = (message.tools ?? []).find(
            (t) => t.name === c.tool && (claimsTemp ? isTempId(t.tool_call_id) : t.status === 'output-error') && !cancelledCallIds.has(t.tool_call_id) && !nameOnlyCancelledCallIds.has(t.tool_call_id)
        );
        if (match) nameOnlyCancelledCallIds.add(match.tool_call_id);
    });
    const parkedCallIds = new Set<string>();
    // The history row of a parked call stays "Awaiting Approval" for good (only the follow-up row records the
    // outcome), so after a reload the recorded outcome - keyed by the model's call id - decides the chip.
    const outcomeByCall: Record<string, ConfirmationResolution> = {};
    Object.values(confirmationResolutions ?? {}).forEach((r) => { if (r.toolCallId) outcomeByCall[r.toolCallId] = r; });
    const rowTools = (message.tools ?? []).map((tool) => {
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
    const looseTools = toolGroups.filter((g): g is ToolGroupItem => g.kind === 'tool').map((g) => g.tool);
    const procedureGroups = toolGroups.filter((g): g is ProcedureGroupItem => g.kind === 'procedure');

    const toToolGroupCall = (tool: NonNullable<MessageType['tools']>[number]): ToolGroupCall => ({
        callId: parkedCallIds.has(tool.tool_call_id) ? undefined : tool.tool_call_id,
        name: tool.name,
        state: tool.status,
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

    // Flow-builder diff/validation/test-run cards ride in tool results (`render` envelope); show them
    // for every tool of a live run, whether or not the collapsed tool rows are expanded.
    const cardOptions = { confirmationOverrides, resolutions: confirmationResolutions, onUpdated: onConfirmationUpdated, onDecided: onConfirmationDecided };
    let toolCards: ReactNode[] = message.kind === 'Tool Result' ? [] : (message.tools ?? [])
        .map((tool, i) => { const card = renderFlowBuilderResult(tool.result, cardOptions) ?? renderDecisionResult(tool.result); return card ? <div key={`card-${tool.tool_call_id || i}`} className="flex w-full flex-col">{card}</div> : null; })
        .filter(Boolean);

    // N06: a persisted `confirmation_request` Tool Result renders as an inline
    // approval card, regardless of the tool-details toggle (approvals must be seen).
    if (message.kind === 'Tool Result') {
        // Persisted history groups a run's Tool Result rows into one message with several tools: show every card.
        const sources = (message.tools ?? []).map((t) => t.result).filter(Boolean);
        const candidates = sources.length ? sources : [message.versions[0]?.content];
        // The recorded outcome is folded into its approval card above; never show the raw JSON as text.
        const visible = candidates.filter((raw) => !isConfirmationResult(raw));
        if (candidates.length && !visible.length) return null;
        const cards = visible
            .map((raw) => renderToolResultCard(raw, cardOptions) ?? renderDecisionResult(raw))
            .filter(Boolean);
        // A reloaded run is one Tool Result message: with tool details on, keep its chips (status labels) and show
        // the approval cards under them instead of returning the cards alone.
        if (cards.length && showToolExecutionDetails && (message.tools?.length ?? 0) > 0) {
            toolCards = cards.map((card, i) => <Fragment key={`persisted-card-${i}`}>{card}</Fragment>);
        } else if (cards.length) return <div className="flex w-full flex-col gap-2">{cards.map((card, i) => <Fragment key={i}>{card}</Fragment>)}</div>;
    }

    // Skip rendering ALL tool-related messages when tool execution details are hidden
    if (!showToolExecutionDetails) {
        // Hide messages with tool-related kinds (stored in DB as text)
        const kind = message.kind;
        if (kind === 'Tool Call' || kind === 'Tool Result') {
            return null;
        }
        // Hide messages that only contain Tool UI components (from socket events)
        const hasToolsOnly = message.tools && message.tools.length > 0 &&
            (!message.versions[0]?.content || message.versions[0].content.trim() === '');
        if (hasToolsOnly) {
            return toolCards.length ? <div className="flex w-full flex-col gap-2">{toolCards}</div> : null;
        }
    }

    return (
        <div className="flex flex-col group relative w-full">
            {showToolExecutionDetails && message.tools && message.tools.length > 0 ? (
                <div className="flex w-full max-w-chat-measure flex-col gap-px">
                    {procedureGroups.map((group) => {
                        const summary = procedureRunSummaries[group.procedureRunId];
                        return (
                            <ProcedureRunRow
                                key={`${message.key}-procedure-${group.procedureRunId}`}
                                calls={group.tools.map(toToolGroupCall)}
                                procedureName={summary?.procedureName ?? 'Procedure'}
                                version={summary?.version}
                                durationMs={summary?.durationMs}
                                onOpenGraph={() => openProcedureGraph(group.procedureRunId)}
                                runStatus={message.runStatus}
                                isHistorical={!message.runStatus}
                                onApprove={handleToolCallApprove}
                                onDeny={handleToolCallDeny}
                            />
                        );
                    })}
                    {looseTools.length > 1 ? (
                        <ToolGroup
                            calls={looseTools.map(toToolGroupCall)}
                            runStatus={message.runStatus}
                            isHistorical={!message.runStatus}
                            onApprove={handleToolCallApprove}
                            onDeny={handleToolCallDeny}
                        />
                    ) : looseTools.length === 1 ? (
                        <Tool key={`${message.key}-tool-0`}>
                            <ToolHeader
                                title={toolTitle(looseTools[0].name, looseTools[0].status)}
                                type={`tool-${looseTools[0].name}` as ToolUIPart['type']}
                                state={looseTools[0].status}
                                durationMs={looseTools[0].durationMs}
                                onRetry={handleRegenerate}
                                onApprove={parkedCallIds.has(looseTools[0].tool_call_id) ? undefined : () => handleToolCallApprove(looseTools[0].tool_call_id)}
                                onDeny={parkedCallIds.has(looseTools[0].tool_call_id) ? undefined : () => handleToolCallDeny(looseTools[0].tool_call_id)}
                            />
                            <ToolContent>
                                <ToolInput input={looseTools[0].parameters} />
                                <ToolOutput
                                    output={looseTools[0].result}
                                    errorText={looseTools[0].error}
                                />
                            </ToolContent>
                        </Tool>
                    ) : null}
                    {toolCards.length > 0 && <div className="mt-1.5 flex w-full flex-col gap-2">{toolCards}</div>}
                    {isAssistant && message.runStatus !== 'Started' && message.runStatus !== 'Queued' && runId && (message.tools ?? []).some((t) => !isInternalKnowledgeTool(t.name)) && (
                        <div className="mt-1.5 flex items-center">
                            <ProposeProcedureAction agentRunName={runId} />
                        </div>
                    )}
                    {/* A live run merges its tool calls and its final answer into one message; without this
                        the answer stayed invisible until the conversation was reloaded. */}
                    {isAssistant && !isEmpty && !message.error && message.kind !== 'Tool Result' && message.kind !== 'Tool Call' && (
                        <div className="mt-2 w-full max-w-chat-measure text-ui-text font-normal leading-[1.65]" data-testid="live-answer-with-tools">
                            <MessageContentWithArtifacts
                                content={message.versions[0]?.content || ''}
                                messageId={message.versions[0]?.id ?? message.key}
                                citations={runKnowledge?.citations}
                                metadata={(message as { metadata?: unknown }).metadata}
                                hideMarkers={citationsPending}
                            />
                            {runDone && runId && <SourcesFooter runId={runId} />}
                        </div>
                    )}
                </div>
            ) : (
                    <Message from={message.from} className={cn(isUser && "max-w-[68%]", !isUser && "!max-w-full")}>
                        <MessageContent
                            className={cn(
                                isUser
                                    ? "!rounded-chat-bubble !bg-chat-bubble !px-3 !py-[7px] text-[13px] leading-[1.55]"
                                    : "w-full max-w-chat-measure text-[13px] leading-[1.65]"
                            )}
                        >
                            {isAssistant && message.reasoning && (
                                <Reasoning
                                    isStreaming={!!message.reasoningStreaming}
                                    defaultOpen={false}
                                    className="border-l-2 border-line pl-[9px]"
                                >
                                    <ReasoningTrigger className="gap-[7px] text-[12px] text-steel data-[state=open]:[&_.reasoning-chevron]:rotate-180">
                                        <BrainIcon className="size-[14px]" />
                                        {message.reasoningStreaming ? (
                                            <Shimmer duration={1}>Thinking...</Shimmer>
                                        ) : (
                                            <p>Thought for a few seconds</p>
                                        )}
                                        <ChevronDownIcon className="reasoning-chevron size-[13px] transition-transform" />
                                    </ReasoningTrigger>
                                    <ReasoningContent>{message.reasoning}</ReasoningContent>
                                </Reasoning>
                            )}
                            {isStopping && <StoppingIndicator />}
                            {/* Show loading state while message is generating */}
                            {showLoading && (
                                <MessageLoadingState
                                    type={showToolExecutionDetails && message.tools?.length ? 'tool-execution' : loadingType}
                                    hasTools={showToolExecutionDetails && !!message.tools && message.tools.length > 0}
                                    toolName={showToolExecutionDetails ? message.tools?.[0]?.name : undefined}
                                />
                            )}
                            {message.runStatus === 'Waiting Authentication' ? <SubscriptionAuthCard runtimeName={message.runtimeName} authReason={message.error} /> : message.error ? (
                                <ChatErrorCard
                                    error={message.error}
                                    onRetry={handleRegenerate}
                                    retryDisabled={isBusy}
                                />
                            ) : message.generatedAudio && message.from === 'assistant' ? (
                                <div className="w-full max-w-md">
                                    <AudioPlayer>
                                        <AudioPlayerElement src={resolveAudioSrc(message.generatedAudio)} />
                                        <AudioPlayerControlBar>
                                            <AudioPlayerPlayButton />
                                            <AudioPlayerTimeDisplay />
                                            <AudioPlayerTimeRange />
                                            <AudioPlayerDurationDisplay />
                                            <AudioPlayerMuteButton />
                                            <AudioPlayerVolumeRange />
                                        </AudioPlayerControlBar>
                                    </AudioPlayer>
                                </div>
                            ) : message.voiceMessage && message.from === 'user' ? (
                                <div className="flex flex-col gap-2 w-full max-w-md">
                                    <AudioPlayer>
                                        <AudioPlayerElement src={resolveAudioSrc(message.voiceMessage)} />
                                        <AudioPlayerControlBar>
                                            <AudioPlayerPlayButton />
                                            <AudioPlayerTimeDisplay />
                                            <AudioPlayerTimeRange />
                                            <AudioPlayerDurationDisplay />
                                            <AudioPlayerMuteButton />
                                            <AudioPlayerVolumeRange />
                                        </AudioPlayerControlBar>
                                    </AudioPlayer>
                                    {message.versions[0]?.content && (
                                        <details className="text-sm rounded-lg border border-line group [&_summary::-webkit-details-marker]:hidden">
                                            <summary className="font-medium cursor-pointer select-none p-3 hover:bg-paper-deep transition-colors rounded-lg group-open:rounded-b-none list-none flex items-center justify-between opacity-80">
                                                <span>Transcript</span>
                                                <svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="transition-transform group-open:rotate-180 opacity-50"><polyline points="6 9 12 15 18 9"></polyline></svg>
                                            </summary>
                                            <div className="p-3 pt-0 border-t border-line mt-2 opacity-90">
                                                <MessageContentWithArtifacts
                                                    content={message.versions[0].content}
                                                    messageId={message.versions[0]?.id ?? message.key}
                                                />
                                            </div>
                                        </details>
                                    )}
                                </div>
                            ) : message.kind === 'Image' ? (
                                <div className="flex flex-col gap-2">
                                    {message.generatedImage ? (
                                        <Image 
                                            src={message.generatedImage} 
                                            alt={message.versions[0]?.content || 'Generated image'}
                                            className="max-w-full h-auto rounded-lg border max-h-[512px] object-contain"
                                            showDownloadButton={true}
                                            onLoad={() => scrollToBottomAfterPaint(false)}
                                        />
                                    ) : (
                                        <Skeleton className="w-full h-[512px] rounded-lg" />
                                    )}
                                    {message.versions[0]?.content && (
                                        <MessageContentWithArtifacts
                                            content={message.versions[0].content}
                                            messageId={message.versions[0]?.id ?? message.key}
                                        />
                                    )}
                                </div>
                            ) : message.kind === 'Video' ? (
                                <div className="flex flex-col gap-2">
                                    {message.generatedVideo ? (
                                        <Video
                                            src={resolveVideoSrc(message.generatedVideo)}
                                            title={message.versions[0]?.content || 'Generated video'}
                                            className="max-w-full"
                                        />
                                    ) : (
                                        <Skeleton className="w-full h-[320px] rounded-lg" />
                                    )}
                                    {message.versions[0]?.content && (
                                        <MessageContentWithArtifacts
                                            content={message.versions[0].content}
                                            messageId={message.versions[0]?.id ?? message.key}
                                        />
                                    )}
                                </div>
                            ) : !message.generatedAudio && !(showLoading && !message.tools) && (
                                <>
                                    {message.attachments?.map((att, idx) => (
                                        <ChatAttachmentCard
                                            key={`${att.name}-${idx}`}
                                            name={att.name}
                                            label={att.label}
                                            previewUrl={att.previewUrl}
                                            className="mb-2 max-w-sm"
                                        />
                                    ))}
                                    {!message.attachments?.length && message.attachment && (
                                        <ChatAttachmentCard
                                            name={message.attachment.name}
                                            label={message.attachment.label}
                                            previewUrl={message.attachment.previewUrl}
                                            className="mb-2 max-w-sm"
                                        />
                                    )}
                                    {isAssistant ? (() => {
                                        // Extract fenced ```ask-user blocks (from the ask_user tool) so any
                                        // agent with it attached renders the interactive question widget,
                                        // not raw fenced markdown — same parsing HubConversationView uses.
                                        const { text, blocks } = splitAskUserBlocks(message.versions[0]?.content || '');
                                        return (
                                            <>
                                                {text && (
                                                    <MessageContentWithArtifacts
                                                        content={text}
                                                        messageId={message.versions[0]?.id ?? message.key}
                                                        citations={runKnowledge?.citations}
                                metadata={(message as { metadata?: unknown }).metadata}
                                                    />
                                                )}
                                                {blocks.map((block, blockIndex) => (
                                                    <HubAskUser
                                                        key={`${message.key}-ask-${blockIndex}`}
                                                        payload={block}
                                                        onSubmit={(answer) =>
                                                            onSendText?.(`Regarding "${block.question}": ${answer}`)
                                                        }
                                                    />
                                                ))}
                                            </>
                                        );
                                    })() : (
                                        <MessageContentWithArtifacts
                                            content={message.versions[0]?.content || ''}
                                            messageId={message.versions[0]?.id ?? message.key}
                                        />
                                    )}
                                </>
                            )}
                        </MessageContent>
                        {runDone && runId && <SourcesFooter runId={runId} />}
                        {/* Actions for assistant messages — hidden at rest, revealed on hover
                            (matches the user-message action row below) so a finished answer
                            reads as plain prose, not a permanent 5-icon toolbar. */}
                        {message.from === 'assistant' && message.versions[0]?.content && (!message.tools || !showToolExecutionDetails) && (
                            <div className="flex flex-wrap items-center gap-1 opacity-0 transition-opacity group-hover:opacity-100 focus-within:opacity-100">
                                <MessageActions
                                    content={message.versions[0].content}
                                    onFeedback={onFeedback}
                                    agentMessageId={message.versions[0].id}
                                    agentRunId={runId}
                                    onRegenerate={handleRegenerate}
                                    regenerateDisabled={isBusy}
                                />
                                {message.injected_memories && message.injected_memories.length > 0 && (
                                    <MemoryContextBadge memoryRecordNames={message.injected_memories} />
                                )}
                            </div>
                        )}
                        {/* Actions for user messages */}
                        {message.from === 'user' && message.versions[0]?.content && (
                            <div className="opacity-0 transition-opacity group-hover:opacity-100 flex items-center gap-2 text-muted-foreground self-end">
                                <CopyButton content={message.versions[0].content} />
                                {message.injected_memories && message.injected_memories.length > 0 && (
                                    <MemoryContextBadge memoryRecordNames={message.injected_memories} />
                                )}
                            </div>
                        )}
                    </Message>
            )}
        </div>
    );
}
