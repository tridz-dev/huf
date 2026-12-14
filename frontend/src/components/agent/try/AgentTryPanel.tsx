/**
 * AgentTryPanel: TryPanel wired to run_agent_draft_test. Works with unsaved
 * edits (getDraftOverrides). Disabled with an explanation until the agent exists.
 */
import { useRef, useState, type ReactNode } from 'react';
import { TryPanel, TemplateChips, type InspectorItem, type TryMessage } from '@/components/builder';
import { Button } from '@/components/ui/button';
import { RechargeButton } from '@/components/hufInference/RechargeButton';
import { isEmptyWalletError } from '@/components/chat/ChatErrorCard';
import { isEndpointUnavailable, runAgentDraftTest, type DraftApprovedCall, type DraftOverrides, type DraftToolCall } from '@/services/agentForm/agentFormApi';

export interface AgentTryPanelProps {
  agentName: string | undefined;
  chatEnabled?: boolean;
  getDraftOverrides: () => DraftOverrides;
  starters?: string[];
  /** Coaching banner slot; receives the last reply's tool-call names. */
  renderBanner?: (last: { toolNames: string[]; response: string | null; errored?: boolean } | null) => ReactNode;
  /** Footer model line, e.g. "Model: Gemini Flash (recommended)". */
  modelLabel?: string;
  badge?: string;
}

/** Provider credential failures read as a friendly message with a link, never the raw backend text. */
export const MISSING_KEY_TEXT = "This agent's model has no API key. Add a key in Providers.";
const MISSING_KEY_RE = /password not found|api[_ ]?key|authentication|unauthori[sz]ed/i;
export const isMissingKeyError = (r: { error?: string | null; error_code?: string | null }) =>
  r.error_code === 'missing_api_key' || (!!r.error && MISSING_KEY_RE.test(r.error));

/** Pull a readable message from a frappe-react-sdk error (_server_messages, exception, message). */
export function serverErrorText(e: unknown): string | null {
  const x = e as { _server_messages?: string; message?: unknown; exception?: string; httpStatus?: number; status?: number; response?: { status?: number } } | null;
  const strip = (t: string) => t.replace(/<[^>]*>/g, '').trim();
  if (x?._server_messages) {
    try {
      const msgs = (JSON.parse(x._server_messages) as string[]).map((m) => {
        try { return strip(String((JSON.parse(m) as { message?: string }).message ?? '')); } catch { return strip(String(m)); }
      }).filter(Boolean);
      if (msgs.length) return msgs.join(' ');
    } catch { /* fall through */ }
  }
  const status = x?.httpStatus ?? x?.status ?? x?.response?.status;
  const exc = typeof x?.exception === 'string' ? x.exception.replace(/^[\w.]+Error:\s*|^[\w.]+:\s*/, '').trim() : '';
  const msg = typeof x?.message === 'string' ? x.message.trim() : '';
  const text = exc || msg;
  if (text) return text;
  return status === 429 ? 'Too many draft tests. Wait a moment and try again.' : null;
}

type ToolCallLike = { status?: string | null; error_message?: string | null; tool_result?: unknown };

function resultObject(c: ToolCallLike): Record<string, unknown> | null {
  let res: unknown = c.tool_result;
  if (typeof res === 'string') { try { res = JSON.parse(res); } catch { return null; } }
  return res && typeof res === 'object' ? (res as Record<string, unknown>) : null;
}

/** True when the call is parked for a human decision (not a failure). */
export function toolCallPending(c: ToolCallLike): boolean {
  if (c.status === 'Failed' || !!c.error_message) return false; // a denied/expired approval is a failure
  if (c.status === 'Awaiting Approval' || c.status === 'Pending') return true;
  const o = resultObject(c);
  if (!o) return false;
  if (o.approval_required === true || o.status === 'approval_required') return true;
  if (o.type === 'confirmation_request' || o.requires_confirmation === true) return String(o.state ?? 'pending').toLowerCase() === 'pending';
  return false;
}

/** A tool call failed if its status/error says so, or its result reports success:false or isError. Awaiting approval is pending, not failed. */
export function toolCallFailed(c: ToolCallLike): boolean {
  if (c.status === 'Failed' || !!c.error_message) return true;
  if (toolCallPending(c)) return false;
  const o = resultObject(c);
  return !!o && (o.success === false || o.isError === true || o.is_error === true);
}

/** The approve-once grant for a parked call, or null when the payload has no grant_key. */
export function approvalGrant(c: ToolCallLike & { tool: string }): DraftApprovedCall | null {
  const o = resultObject(c);
  const hash = o && typeof o.grant_key === 'string' ? o.grant_key : '';
  // The grant is keyed on the parked row's own tool name (e.g. `remote_site:create_document`), not the model-facing one.
  const tool = o && typeof o.grant_tool === 'string' && o.grant_tool ? o.grant_tool : c.tool;
  const nonce = o && typeof o.grant_nonce === 'string' ? o.grant_nonce : '';
  return toolCallPending(c) && hash && nonce ? { tool, grant_key: hash, nonce } : null;
}

function approvalDetail(c: DraftToolCall): string {
  const o = resultObject(c);
  const summary = o?.summary && typeof o.summary === 'object' ? (o.summary as Record<string, unknown>) : null;
  const text = summary ? [summary.title, summary.description, summary.text].find((v) => typeof v === 'string') : null;
  if (typeof text === 'string' && text) return text;
  const raw = typeof c.tool_args === 'string' ? c.tool_args : c.tool_args ? JSON.stringify(c.tool_args) : '';
  return raw.length > 240 ? `${raw.slice(0, 240)}…` : raw;
}

/** Inline approve/deny for one parked call. Approving re-runs the test once with that call allowed, in memory only. */
export function DraftApprovalCard({ call, onApprove, disabled }: { call: DraftToolCall; onApprove: (g: DraftApprovedCall) => void; disabled?: boolean }) {
  const [decision, setDecision] = useState<'approved' | 'denied' | null>(null);
  const grant = approvalGrant(call);
  if (!grant) return null;
  const detail = approvalDetail(call);
  return (
    <div data-testid="draft-approval" className="mt-2 rounded-md border border-line bg-panel p-3 text-ui-text">
      <p className="font-medium text-ink">{call.tool} needs approval</p>
      {detail && <p className="mt-1 break-words text-steel">{detail}</p>}
      {decision === null ? (
        <>
          <p className="mt-1 text-steel">Approving runs this tool for real, once, and re-runs this test. Nothing from the test is saved.</p>
          <div className="mt-2 flex gap-2">
            <Button size="sm" disabled={disabled} onClick={() => { setDecision('approved'); onApprove(grant); }}>Approve and run</Button>
            <Button size="sm" variant="outline" disabled={disabled} onClick={() => setDecision('denied')}>Deny</Button>
          </div>
        </>
      ) : (
        <p className="mt-1 text-steel">{decision === 'approved' ? 'Approved. Re-running the test.' : 'Denied. The tool did not run.'}</p>
      )}
    </div>
  );
}

const clip = (v?: string | null) => (v ? (v.length > 1500 ? `${v.slice(0, 1500)}…` : v) : undefined);

const secs = (ms: number) => `${(ms / 1000).toFixed(1)}s`;

export function AgentTryPanel({ agentName, chatEnabled = true, getDraftOverrides, starters = [], renderBanner, modelLabel, badge = 'Draft · not published' }: AgentTryPanelProps) {
  const [messages, setMessages] = useState<TryMessage[]>([]);
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState(false);
  const [runId, setRunId] = useState<string>();
  const [last, setLast] = useState<{ toolNames: string[]; response: string | null; errored?: boolean } | null>(null);
  const seq = useRef(0);

  if (!agentName) {
    return (
      <div data-testid="try-disabled" className="flex min-h-96 flex-col items-center justify-center rounded-lg border border-line bg-panel p-6 text-center">
        <h2 className="text-ui-text font-semibold text-ink">Try it</h2>
        <p className="mt-1 max-w-xs text-ui-text text-steel">Create the agent first, then you can test it here with your latest edits, before publishing.</p>
      </div>
    );
  }

  const send = async (text = draft, grants: DraftApprovedCall[] = []) => {
    const prompt = text.trim();
    if (!prompt || busy) return;
    const id = ++seq.current;
    setDraft('');
    setBusy(true);
    setMessages((m) => [...m, { id: `u${id}`, from: 'user', content: prompt }, { id: `r${id}`, from: 'reply', pending: true, content: 'Thinking…' }]);
    const settle = (patch: Partial<TryMessage>) =>
      setMessages((m) => m.map((x) => (x.id === `r${id}` ? { ...x, pending: false, ...patch } : x)));
    try {
      const r = await runAgentDraftTest(agentName, prompt, getDraftOverrides(), grants);
      const inspector: InspectorItem[] = [
        ...(r.tool_calls ?? []).map((c) => ({ kind: 'call' as const, label: c.tool, detail: c.error_message ?? undefined, args: clip(c.tool_args), result: clip(c.tool_result), failed: toolCallFailed(c), pending: toolCallPending(c) })),
        { kind: 'metric', label: secs(r.latency_ms) },
        ...(r.tokens?.total ? [{ kind: 'metric' as const, label: `${r.tokens.total} tokens` }] : []),
      ];
      setRunId(r.agent_run_id);
      setLast({ toolNames: (r.tool_calls ?? []).map((c) => c.tool), response: r.response, errored: !r.success });
      const failure = r.error_code === 'huf_inference_disconnected'
        ? <span>HUF Inference is disconnected. Reconnect it in <a className="underline" href="/huf/providers">Providers</a> to continue.</span>
        : isMissingKeyError(r)
        ? <span>{MISSING_KEY_TEXT.replace(' Add a key in Providers.', '')} Add a key in <a className="underline" href="/huf/providers">Providers</a>.</span>
        : (r.error || 'That run did not finish. Check the details.');
      const awaiting = (r.tool_calls ?? []).some(toolCallPending);
      const parked = (r.tool_calls ?? []).filter((c) => approvalGrant(c));
      const note = awaiting && !parked.length ? ' A tool in this test needs approval, but it cannot be approved here, so it did not run. Approve it from Chat.' : '';
      const cards = parked.map((c, i) => (
        <DraftApprovalCard key={`${id}-${i}`} call={c} onApprove={(g) => void send(prompt, [...grants, g])} />
      ));
      const walletText = [r.error, r.response].find((t) => !!t && isEmptyWalletError(t));
      if (walletText) {
        settle({ content: <div><span>{walletText}</span><RechargeButton className="mt-2" onComplete={() => void send(prompt, grants)} /></div>, inspector });
        return;
      }
      settle({ content: r.success ? <>{`${r.response ?? ''}${note}`}{cards}</> : failure, inspector });
    } catch (e) {
      settle({
        content: isEndpointUnavailable(e)
          ? 'Draft testing is unavailable on this server.'
          : (serverErrorText(e) ?? 'Could not run the test. Try again.'),
        inspector: [{ kind: 'call', label: 'Failed', failed: true }],
      });
    } finally {
      setBusy(false);
    }
  };

  const reset = () => { setMessages([]); setRunId(undefined); setLast(null); setDraft(''); };

  const coaching = renderBanner?.(last);
  const banner = chatEnabled ? coaching : (
    <>
      <p className="px-4 py-3 text-ui-text text-steel">
        Chat in HUF is off. You can still send a test prompt to this draft. Each test runs on its own.
      </p>
      {coaching}
    </>
  );

  return (
    <TryPanel badge={badge} onReset={reset} messages={messages} draft={draft} onDraftChange={setDraft}
      onSend={() => void send()} busy={busy} banner={banner}
      empty={starters.length > 0 ? <TemplateChips label="Suggestions" items={starters.map((s) => ({ id: s, label: s }))} onPick={(s) => void send(s)} /> : undefined}
      footer={<>
        <span>{modelLabel}</span>
        {runId && <Button asChild variant="link" size="sm"><a href={`/executions/${runId}`}>View run details</a></Button>}
      </>} />
  );
}
