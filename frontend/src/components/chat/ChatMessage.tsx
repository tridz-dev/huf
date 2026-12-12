import { Fragment, type ReactNode } from 'react';
import { KNOWLEDGE_SEARCH_TOOL, toolTitle } from './stream/streamTools';
import { renderDecisionResult } from './decision/DecisionToolCard';
import { useNavigate } from 'react-router-dom';
import { BrainIcon, ChevronDownIcon } from 'lucide-react';
import { cn } from "@/lib/utils";
import { Message, MessageContent } from '@/components/ai-elements/message';
import { Tool, ToolHeader, ToolContent, ToolInput, ToolOutput, ToolGroup, ProcedureRunRow, type ToolGroupCall } from '@/components/ai-elements/tool';
import { useProcedureRunLookup } from './useProcedureRunLookup';
import { useProcedureRunSummaries } from './useProcedureRunSummaries';
import { Reasoning, ReasoningTrigger, ReasoningContent } from '@/components/ai-elements/reasoning';
import { Shimmer } from '@/components/ai-elements/shimmer';
import { Loader } from '@/components/ai-elements/loader';
import type { ToolUIPart } from 'ai';
import type { ExtendedToolState } from '../ai-elements/types';
import { HubAskUser, splitAskUserBlocks } from '../hub/HubAskUser';
import { MessageActions } from './MessageActions';
import { SourcesFooter } from '@/components/knowledge/run/SourcesFooter';
import { useRunKnowledge } from '@/lib/knowledge/useRunKnowledge';
import { isInternalKnowledgeTool } from '@/lib/knowledge/toolGroupSummary';
import { ProposeProcedureAction, MIN_TOOL_CALLS_FOR_PROCEDURE } from './ProposeProcedureAction';
import { MessageLoadingState } from './MessageLoadingState';
import { StoppingIndicator } from './composer/StoppingIndicator';
import { ChatErrorCard, StoppedNotice, isStoppedByUser } from './ChatErrorCard';
import { SubscriptionAuthCard } from './realtime/SubscriptionAuthCard';
import { CopyButton } from './CopyButton';
import { Image } from '@/components/ai-elements/image';
import { Video } from '@/components/ai-elements/video';
import { Skeleton } from '@/components/ui/skeleton';
import type { MessageType } from './types';
import { approvalStateOf } from './confirmation/confirmationHistory';
import { renderFlowBuilderResult, renderToolResultCard } from './flow-builder-cards';
import type { ToolConfirmation } from '@/services/toolConfirmation/toolConfirmationApi';
import { isConfirmationResult, type ConfirmationResolution } from './confirmation/confirmationResult';
import { deriveToolRows, groupToolRows } from './confirmation/toolRowState';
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
import { resolveAudioSrc, resolveVideoSrc } from './stream/mediaSrc';

/** Shown while a run is still working and has no answer text yet (U-11). */
export function RunningLine({ label = 'Working...' }: { label?: string }) {
    return (
        <div className="flex items-center gap-2 py-1 text-xs text-steel" role="status" aria-live="polite">
            <Loader size={13} />
            <Shimmer duration={1.4}>{label}</Shimmer>
        </div>
    );
}

interface ChatMessageProps {
    message: MessageType;
    /** Model name shown in the assistant action row, e.g. "gpt-4-turbo". */
    agentModel?: string;
    /** Keep the action row visible without hover/focus (the latest answer). */
    showActionsAtRest?: boolean;
    showToolExecutionDetails?: boolean;
    status: 'submitted' | 'streaming' | 'ready' | 'error';
    loadingType?: LoadingType;
    onFeedback: (feedback: 'Thumbs Up' | 'Thumbs Down', options?: { agentMessageId?: string; comments?: string }) => void | boolean | Promise<boolean | void>;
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
    /** The run has been pending for over 10 minutes: show a neutral hint (never a failure). */
    stillRunning?: boolean;
    /** Re-queries the run on the server. */
    onCheckStatus?: () => void;
}

export function ChatMessage({
    message,
    agentModel,
    showActionsAtRest = false,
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
    stillRunning = false,
    onCheckStatus,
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

    // Approvals are decided on the ToolConfirmationCard (huf.ai.tool_confirmation.decide);
    // a tool row only reports that it is awaiting one.
    const toolState = (tool: NonNullable<MessageType['tools']>[number]): ExtendedToolState => {
        // deriveToolRows already settled cancelled / denied outcomes (recorded or resolved); keep them.
        if (tool.status === 'output-cancelled' || tool.status === 'output-denied') return tool.status;
        const approval = approvalStateOf(tool.result, confirmationOverrides ?? {});
        if (approval === 'pending') return 'approval-requested';
        if (approval === 'denied') return 'output-denied';
        return tool.status;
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

    const { rowTools, parkedCallIds } = deriveToolRows(message.tools ?? [], confirmationOverrides, confirmationResolutions);
    const { looseTools, procedureGroups } = groupToolRows(rowTools, procedureRunByToolCallId);

    const toToolGroupCall = (tool: NonNullable<MessageType['tools']>[number]): ToolGroupCall => ({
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

    const hasTools = showToolExecutionDetails && !!message.tools && message.tools.length > 0;
    // A persisted `Tool Result` record's content is the call narrative, which the
    // tool rows already show; any other message that carries tools (live answer
    // that streamed after its tool calls) also has its own answer text to render.
    const isToolRecord = message.kind === 'Tool Result';
    const showBody = !hasTools || (!isToolRecord && !isEmpty);

    return (
        <article
            className="flex flex-col group relative w-full gap-2"
            aria-label={isUser ? 'You' : message.error ? 'Assistant error' : 'Assistant'}
        >
            {hasTools && (
                <div className="flex w-full flex-col gap-px">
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
                            />
                        );
                    })}
                    {looseTools.length > 1 ? (
                        <ToolGroup
                            calls={looseTools.map(toToolGroupCall)}
                            runStatus={message.runStatus}
                            isHistorical={!message.runStatus}
                        />
                    ) : looseTools.length === 1 ? (
                        <Tool key={`${message.key}-tool-0`}>
                            <ToolHeader
                                title={toolTitle(looseTools[0].name, looseTools[0].status)}
                                type={`tool-${looseTools[0].name}` as ToolUIPart['type']}
                                state={toolState(looseTools[0])}
                                durationMs={looseTools[0].durationMs}
                                onRetry={handleRegenerate}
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
                    {isAssistant && isEmpty && (message.runStatus === 'Started' || message.runStatus === 'Queued') && (
                        <RunningLine />
                    )}
                    {toolCards.length > 0 && <div className="mt-1.5 flex w-full flex-col gap-2">{toolCards}</div>}
                    {isAssistant && message.runStatus !== 'Started' && message.runStatus !== 'Queued' && runId && (message.tools ?? []).filter((t) => !isInternalKnowledgeTool(t.name)).length >= MIN_TOOL_CALLS_FOR_PROCEDURE && (
                        <div className="mt-1.5 flex items-center">
                            <ProposeProcedureAction agentRunName={runId} />
                        </div>
                    )}
                </div>
            )}
            {showBody && (
                    <Message from={message.from} className={cn("relative", isUser && "max-w-[68%]", !isUser && "!max-w-full")}>
                        <MessageContent
                            data-testid={hasTools && !isUser ? 'live-answer-with-tools' : undefined}
                            className={cn(
                                isUser
                                    ? "!rounded-chat-bubble !bg-chat-bubble !px-3 !py-[7px] text-body-text leading-[1.55]"
                                    : cn("w-full max-w-chat-measure text-body-text leading-[1.65]", message.error && !isStoppedByUser(message.error) && "max-w-none")
                            )}
                        >
                            {isAssistant && message.reasoning && (
                                <Reasoning
                                    isStreaming={!!message.reasoningStreaming}
                                    defaultOpen={false}
                                    className="border-l-2 border-line pl-[9px]"
                                >
                                    <ReasoningTrigger className="gap-[7px] text-xs text-steel data-[state=open]:[&_.reasoning-chevron]:rotate-180">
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
                            {showLoading && stillRunning && onCheckStatus && (
                                <p className="mt-1 text-xs text-steel" data-testid="still-running-hint">
                                    Still running &mdash;{' '}
                                    <button
                                        type="button"
                                        onClick={onCheckStatus}
                                        className="font-medium text-ink underline underline-offset-2"
                                    >
                                        Check status
                                    </button>
                                </p>
                            )}
                            {message.runStatus === 'Waiting Authentication' ? <SubscriptionAuthCard runtimeName={message.runtimeName} authReason={message.error} /> : message.error && isStoppedByUser(message.error) ? (
                                <>
                                    {!isEmpty && (
                                        <MessageContentWithArtifacts
                                            content={message.versions[0].content}
                                            messageId={message.versions[0]?.id ?? message.key}
                                        />
                                    )}
                                    <StoppedNotice />
                                </>
                            ) : message.error ? (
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
                                    {message.moreAttachments?.map((extra, i) => (
                                        <ChatAttachmentCard
                                            key={`${extra.name}-${i}`}
                                            name={extra.name}
                                            label={extra.label}
                                            previewUrl={extra.previewUrl}
                                            className="mb-2 max-w-sm"
                                        />
                                    ))}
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
                                                        hideMarkers={citationsPending}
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
                        {/* Action row: absolutely positioned under the message so it never changes the
                            turn spacing (U-02). Revealed on hover and keyboard focus (not hover-only);
                            the latest answer keeps it visible at rest. */}
                        {isAssistant && !isEmpty && !isToolRecord && !message.error && (
                            <div className={cn(
                                "absolute left-0 top-full -mt-1 z-[1] flex items-center gap-1 transition-opacity focus-within:opacity-100 group-hover:opacity-100",
                                showActionsAtRest ? "opacity-100" : "opacity-0"
                            )}>
                                <MessageActions
                                    content={message.versions[0].content}
                                    onFeedback={onFeedback}
                                    agentMessageId={message.versions[0].id}
                                    agentRunId={runId}
                                    model={agentModel}
                                    createdAt={message.createdAt}
                                    onRegenerate={handleRegenerate}
                                    regenerateDisabled={isBusy}
                                />
                                {message.injected_memories && message.injected_memories.length > 0 && (
                                    <MemoryContextBadge memoryRecordNames={message.injected_memories} />
                                )}
                            </div>
                        )}
                        {/* Actions for user messages */}
                        {isUser && message.versions[0]?.content && (
                            <div className="absolute right-0 top-full -mt-1 z-[1] flex items-center gap-1 text-muted-foreground opacity-0 transition-opacity focus-within:opacity-100 group-hover:opacity-100">
                                <CopyButton content={message.versions[0].content} what="message" className="size-6" />
                                {message.injected_memories && message.injected_memories.length > 0 && (
                                    <MemoryContextBadge memoryRecordNames={message.injected_memories} />
                                )}
                            </div>
                        )}
                    </Message>
            )}
        </article>
    );
}
