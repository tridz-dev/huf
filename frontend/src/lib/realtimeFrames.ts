/**
 * Parser for the JSON frames the realtime voice sidecar relays from OpenAI's
 * Realtime API (GA protocol). Pure, so the wire handling is unit-testable
 * without a browser or an AudioContext.
 *
 * The GA API renamed the beta `response.audio*` events to
 * `response.output_audio*`; both spellings are accepted.
 */
export type RealtimeFrame =
  | { kind: 'audio'; base64: string; itemId?: string }
  | { kind: 'speech_started'; id?: string }
  | { kind: 'agent_delta'; id?: string; text: string }
  | { kind: 'agent_done'; id?: string; text: string }
  | { kind: 'user_done'; id?: string; text: string }
  | { kind: 'error'; message: string; code?: string; fatal: boolean }
  | { kind: 'other' };

/** The realtime provider's PCM16 output rate; playback must use it. */
export const REALTIME_PCM_RATE = 24000;

interface RawFrame {
  type?: string;
  delta?: string;
  transcript?: string;
  item_id?: string;
  response_id?: string;
  error?: { message?: string; code?: string; type?: string };
}

/**
 * Provider error codes after which the session cannot continue. Anything else
 * (response_cancel_not_active, a rejected session.update field, a rate-limit
 * notice) leaves the socket open, so the call must survive it.
 */
const FATAL_ERROR_CODES = new Set([
  'invalid_api_key',
  'insufficient_quota',
  'session_expired',
  'beta_api_shape_disabled',
  'model_not_found',
  'authentication_error',
]);

export function isFatalRealtimeError(code?: string): boolean {
  return !!code && FATAL_ERROR_CODES.has(code);
}

export function parseRealtimeFrame(raw: string): RealtimeFrame {
  let parsed: RawFrame;
  try {
    parsed = JSON.parse(raw) as RawFrame;
  } catch {
    return { kind: 'other' };
  }
  switch (parsed?.type) {
    case 'response.output_audio.delta':
    case 'response.audio.delta':
      return parsed.delta
        ? { kind: 'audio', base64: parsed.delta, itemId: parsed.item_id }
        : { kind: 'other' };
    case 'input_audio_buffer.speech_started':
      return { kind: 'speech_started', id: parsed.item_id };
    case 'response.output_audio_transcript.delta':
    case 'response.audio_transcript.delta':
      return parsed.delta
        ? { kind: 'agent_delta', id: parsed.item_id ?? parsed.response_id, text: parsed.delta }
        : { kind: 'other' };
    case 'response.output_audio_transcript.done':
    case 'response.audio_transcript.done':
      return { kind: 'agent_done', id: parsed.item_id ?? parsed.response_id, text: parsed.transcript ?? '' };
    case 'conversation.item.input_audio_transcription.completed':
      return { kind: 'user_done', id: parsed.item_id, text: (parsed.transcript ?? '').trim() };
    case 'error':
      return {
        kind: 'error',
        message: parsed.error?.message ?? 'Realtime provider error',
        code: parsed.error?.code,
        fatal: isFatalRealtimeError(parsed.error?.code),
      };
    default:
      return { kind: 'other' };
  }
}

export interface TranscriptTurnLike {
  id: string;
  role: 'user' | 'agent';
  text: string;
  final: boolean;
}

/**
 * Reserve the user's slot in the transcript the moment they start speaking.
 *
 * The provider transcribes the user's audio asynchronously, so the transcript
 * arrives after the agent has started answering. Reserving the slot at
 * `speech_started` (item id shared with the later transcript event) keeps the
 * user's line above the agent's reply. Idempotent per id.
 */
export function reserveUserTurn<T extends TranscriptTurnLike>(turns: T[], id: string): T[] {
  if (turns.some((t) => t.id === id)) return turns;
  return [...turns, { id, role: 'user', text: '', final: false } as T];
}

/**
 * Fill (or create) the user's turn with its final transcript. A blank
 * transcript (noise, a cough) removes the reserved slot instead of leaving an
 * empty line.
 */
export function resolveUserTurn<T extends TranscriptTurnLike>(turns: T[], id: string, text: string): T[] {
  const index = turns.findIndex((t) => t.id === id);
  if (!text) return index === -1 ? turns : turns.filter((t) => t.id !== id);
  if (index === -1) return [...turns, { id, role: 'user', text, final: true } as T];
  const next = [...turns];
  next[index] = { ...next[index], text, final: true };
  return next;
}

/**
 * Milliseconds of an output item that were actually played, for
 * `conversation.item.truncate` after a barge-in (so the model's context holds
 * what the caller heard, not what was merely generated).
 */
export function playedAudioMs(startedAt: number, now: number, scheduledMs: number): number {
  return Math.max(0, Math.min(scheduledMs, Math.round((now - startedAt) * 1000)));
}
