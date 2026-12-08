/**
 * Parser for the JSON frames the realtime voice sidecar relays from OpenAI's
 * Realtime API (GA protocol). Pure, so the wire handling is unit-testable
 * without a browser or an AudioContext.
 *
 * The GA API renamed the beta `response.audio*` events to
 * `response.output_audio*`; both spellings are accepted.
 */
export type RealtimeFrame =
  | { kind: 'audio'; base64: string }
  | { kind: 'agent_delta'; id?: string; text: string }
  | { kind: 'agent_done'; id?: string; text: string }
  | { kind: 'user_done'; id?: string; text: string }
  | { kind: 'error'; message: string }
  | { kind: 'other' };

/** The realtime provider's PCM16 output rate; playback must use it. */
export const REALTIME_PCM_RATE = 24000;

interface RawFrame {
  type?: string;
  delta?: string;
  transcript?: string;
  item_id?: string;
  response_id?: string;
  error?: { message?: string };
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
      return parsed.delta ? { kind: 'audio', base64: parsed.delta } : { kind: 'other' };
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
      return { kind: 'error', message: parsed.error?.message ?? 'Realtime provider error' };
    default:
      return { kind: 'other' };
  }
}
