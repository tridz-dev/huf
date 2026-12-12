import { SECTION_LABEL } from './agentFormModel';
import type { SaveOutcome } from './useAgentSections';

export interface AttachMessage {
  kind: 'success' | 'error' | 'info';
  title: string;
  description?: string;
  /** True when the link is on screen but not stored: offer a Retry. */
  retry?: boolean;
}

/**
 * Honest toast copy for an attach / turn off / remove action that autosaves.
 * Distinguishes: stored, stored but another section failed (partial), not stored, or no agent yet.
 */
export function attachMessage(source: string, verb: string, out: SaveOutcome): AttachMessage {
  const title = `${source} ${verb}`;
  const knowledgeSaved = out.saved.includes('knowledge');
  if (out.local) return { kind: 'info', title, description: 'It will be saved with the agent.' };
  if (out.failed && knowledgeSaved) {
    const label = out.failed.section === 'form' ? 'other' : SECTION_LABEL[out.failed.section];
    return { kind: 'info', title: `${title} and saved`, description: `Your ${label} changes did not save: ${out.failed.message}` };
  }
  if (out.failed) {
    return { kind: 'error', title: `${title} here, but not saved`, description: `${out.failed.message} Nothing was lost; it is still on screen.`, retry: true };
  }
  if (knowledgeSaved) return { kind: 'success', title, description: 'Saved to the agent. Runs will use it right away.' };
  return { kind: 'info', title, description: 'Already up to date.' };
}
