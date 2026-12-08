import { describe, expect, it } from 'vitest';
import { parseRealtimeFrame } from './realtimeFrames';

describe('parseRealtimeFrame', () => {
  it('reads GA audio deltas', () => {
    expect(parseRealtimeFrame('{"type":"response.output_audio.delta","delta":"AAA="}')).toEqual({
      kind: 'audio',
      base64: 'AAA=',
    });
  });

  it('still reads the retired beta event names', () => {
    expect(parseRealtimeFrame('{"type":"response.audio.delta","delta":"AAA="}').kind).toBe('audio');
    expect(parseRealtimeFrame('{"type":"response.audio_transcript.done","transcript":"hi"}')).toEqual({
      kind: 'agent_done',
      id: undefined,
      text: 'hi',
    });
  });

  it('reads agent transcript deltas and the final text with the item id', () => {
    expect(
      parseRealtimeFrame('{"type":"response.output_audio_transcript.delta","delta":"Par","item_id":"i1"}'),
    ).toEqual({ kind: 'agent_delta', id: 'i1', text: 'Par' });
    expect(
      parseRealtimeFrame('{"type":"response.output_audio_transcript.done","transcript":"Paris.","item_id":"i1"}'),
    ).toEqual({ kind: 'agent_done', id: 'i1', text: 'Paris.' });
  });

  it('reads the transcribed user turn', () => {
    expect(
      parseRealtimeFrame(
        '{"type":"conversation.item.input_audio_transcription.completed","transcript":" What is the capital? ","item_id":"u1"}',
      ),
    ).toEqual({ kind: 'user_done', id: 'u1', text: 'What is the capital?' });
  });

  it('surfaces provider errors and ignores junk', () => {
    expect(parseRealtimeFrame('{"type":"error","error":{"message":"boom"}}')).toEqual({
      kind: 'error',
      message: 'boom',
      code: undefined,
      fatal: false,
    });
    expect(parseRealtimeFrame('not json')).toEqual({ kind: 'other' });
    expect(parseRealtimeFrame('{"type":"session.created"}')).toEqual({ kind: 'other' });
  });

  it('marks only known-fatal provider errors as fatal', () => {
    const soft = parseRealtimeFrame('{"type":"error","error":{"code":"response_cancel_not_active","message":"x"}}');
    expect(soft).toMatchObject({ kind: 'error', fatal: false, code: 'response_cancel_not_active' });
    const hard = parseRealtimeFrame('{"type":"error","error":{"code":"invalid_api_key","message":"bad"}}');
    expect(hard).toMatchObject({ kind: 'error', fatal: true });
    expect(parseRealtimeFrame('{"type":"error"}')).toMatchObject({ kind: 'error', fatal: false });
  });
});
