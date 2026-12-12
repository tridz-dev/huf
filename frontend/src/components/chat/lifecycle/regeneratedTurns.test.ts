import { describe, expect, it } from 'vitest';
import type { MessageType } from '../types';
import { countUserOccurrences, hideRegeneratedTurns, markRegenerated } from './regeneratedTurns';

const msg = (key: string, from: 'user' | 'assistant', content: string): MessageType => ({
  key,
  from,
  versions: [{ id: key, content }],
});

describe('regeneratedTurns', () => {
  const base = [msg('u1', 'user', 'hello'), msg('a1', 'assistant', 'hi')];

  it('counts occurrences of the same user text', () => {
    expect(countUserOccurrences(base, 'hello')).toBe(1);
    expect(countUserOccurrences(base, ' hello ')).toBe(1);
    expect(countUserOccurrences(base, 'other')).toBe(0);
  });

  it('hides only the regenerated duplicate and keeps both answers', () => {
    const marks = markRegenerated({}, 'hello', countUserOccurrences(base, 'hello'));
    const after = [...base, msg('user-2', 'user', 'hello'), msg('a2', 'assistant', 'hi again')];
    const shown = hideRegeneratedTurns(after, marks);
    expect(shown.map((m) => m.key)).toEqual(['u1', 'a1', 'a2']);
  });

  it('keeps a later, deliberate repeat of the same text', () => {
    const marks = markRegenerated({}, 'hello', 1);
    const after = [
      ...base,
      msg('u2', 'user', 'hello'),
      msg('a2', 'assistant', 'x'),
      msg('u3', 'user', 'hello'),
    ];
    expect(hideRegeneratedTurns(after, marks).map((m) => m.key)).toEqual(['u1', 'a1', 'a2', 'u3']);
  });

  it('is a no-op without marks and idempotent when marking twice', () => {
    expect(hideRegeneratedTurns(base, {})).toBe(base);
    const once = markRegenerated({}, 'hello', 1);
    expect(markRegenerated(once, 'hello', 1)).toBe(once);
  });
});
