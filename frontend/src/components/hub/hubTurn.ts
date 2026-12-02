import type { ChatMessage } from '@/services/chatApi';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import type { HubReadiness } from '@/services/hubApi';

/** A Hub message; `toolResults` are raw tool outputs shown as cards (flow diff / validation / approval). */
export interface HubMessage {
  role: 'user' | 'assistant';
  content: string;
  _key?: string;
  toolResults?: string[];
}

const TOOL_RESULT = 'Tool Result';
const isToolRow = (m: ChatMessage) => m.kind === TOOL_RESULT || m.kind === 'Tool Call';

/** Tool results recorded after the latest user message: what the turn that just finished produced. */
export function toolResultsOfLastTurn(rows: ChatMessage[]): string[] {
  let lastUser = -1;
  rows.forEach((m, i) => { if (!m.isAgent && !isToolRow(m)) lastUser = i; });
  return rows.slice(lastUser + 1).filter((m) => m.kind === TOOL_RESULT).map((m) => m.content);
}

/** Saved conversation rows to Hub messages: tool results fold into the assistant message that follows them. */
export function hubMessagesFromRows(rows: ChatMessage[]): HubMessage[] {
  const out: HubMessage[] = [];
  let pending: string[] = [];
  const flush = (content: string, key?: string) => {
    out.push({ role: 'assistant', content, _key: key, toolResults: pending.length ? pending : undefined });
    pending = [];
  };
  rows.forEach((m) => {
    if (m.kind === TOOL_RESULT) pending.push(m.content);
    else if (m.kind === 'Tool Call') return;
    else if (m.isAgent) flush(m.content, m.id);
    else {
      if (pending.length) flush('');
      out.push({ role: 'user', content: m.content, _key: m.id });
    }
  });
  if (pending.length) flush('');
  return out;
}

export const NOT_CONFIGURED_MESSAGE = 'Hub Orchestrator agent is not configured yet. Go to Agents to set one up.';

/** Message shown when a send fails: the real reason, not a blanket "not configured". */
export function describeSendFailure(error: unknown, readiness: HubReadiness | null): string {
  if (readiness && !readiness.orchestrator.present) return NOT_CONFIGURED_MESSAGE;
  const reason = getFrappeErrorMessage(error).trim();
  const generic = !reason || reason === 'An error occurred' || reason.startsWith('An unexpected error occurred');
  return !generic
    ? `Hub Orchestrator could not answer: ${reason}`
    : 'Hub Orchestrator could not answer. Check the run in Executions for details.';
}
