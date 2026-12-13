import type { MessageType } from '../types';

/**
 * Regenerate / Retry of the LAST turn is a server operation (`regenerate`): the stored user
 * message is re-run, no second user message is saved, and the superseded reply rows are marked
 * hidden. These helpers keep the live transcript in step with that.
 */

const normalize = (text: string | undefined) => (text ?? '').trim();
const userText = (m: MessageType) => normalize(m.versions[0]?.content);

/** True when `text` is the newest user message, i.e. the turn the server can regenerate. */
export function isLastUserTurn(messages: MessageType[], text: string): boolean {
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    if (messages[i].from === 'user' && userText(messages[i])) return userText(messages[i]) === normalize(text);
  }
  return false;
}

/** Drops everything after the newest user message (the reply being regenerated). */
export function dropRepliesAfterLastUser(messages: MessageType[]): MessageType[] {
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    if (messages[i].from === 'user') return i === messages.length - 1 ? messages : messages.slice(0, i + 1);
  }
  return messages;
}

const isMarker = (m: MessageType) => m.key.startsWith('failed-') || m.key.startsWith('cancelled-');

/**
 * Failed / stopped markers restored from run records belong to one attempt. Once the same turn
 * has a row from another run (a regenerate started or answered), the older marker goes away.
 */
export function dropSupersededMarkers(messages: MessageType[]): MessageType[] {
  if (!messages.some(isMarker)) return messages;
  const drop = new Set<string>();
  let start = 0;
  const flush = (end: number) => {
    const turn = messages.slice(start, end);
    for (const marker of turn.filter((m) => isMarker(m) && m.from === 'assistant')) {
      const newer = turn.some(
        (m) =>
          m !== marker &&
          m.from === 'assistant' &&
          !(isMarker(m) && m.agentRunId === marker.agentRunId) &&
          m.agentRunId !== marker.agentRunId
      );
      if (newer) drop.add(marker.key);
    }
  };
  messages.forEach((m, i) => {
    if (m.from === 'user' && i > start) {
      flush(i);
      start = i;
    }
  });
  flush(messages.length);
  return drop.size === 0 ? messages : messages.filter((m) => !drop.has(m.key));
}
