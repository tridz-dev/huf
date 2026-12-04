import { collectResolutions } from '@/components/chat/confirmation/confirmationResult';
import { normalize, type ToolConfirmation } from '@/services/toolConfirmation/toolConfirmationApi';
import type { ApprovalEvent } from '@/hooks/useChatSocket';

/** The confirmation an `approval-requested` / `approval-resolved` socket event carries, or null. */
export function confirmationFromEvent(event: ApprovalEvent): ToolConfirmation | null {
  const c = event.confirmation;
  return c && typeof c === 'object' && typeof (c as { id?: unknown }).id === 'string' ? normalize(c) : null;
}

export interface OutcomeWatch {
  id: string;
  /** Saved messages of the conversation (the recorded `confirmation_result` lands there). */
  fetchContents: () => Promise<string[]>;
  /** True once something else (a socket event) already settled the card. */
  isSettled: () => boolean;
  sleep?: (ms: number) => Promise<void>;
  tries?: number;
  everyMs?: number;
}

const wait = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

/**
 * Fallback for a missed socket event: after an approval, look for its recorded outcome in the saved messages
 * every few seconds (about two minutes at most). Returns the resolved state, or null when none showed up.
 */
export async function watchApprovalOutcome(w: OutcomeWatch): Promise<ToolConfirmation | null> {
  const { tries = 40, everyMs = 3000, sleep = wait } = w;
  for (let i = 0; i < tries; i++) {
    await sleep(everyMs);
    if (w.isSettled()) return null;
    const contents = await w.fetchContents().catch(() => [] as string[]);
    const found = collectResolutions(contents)[w.id];
    if (found) {
      return { type: 'confirmation_request', id: w.id, tool: '', state: found.state, outcome: found.outcome, expires_at: null, summary: { action: null, recipient_count: null, template: null, channel: null, sample: null } };
    }
  }
  return null;
}
