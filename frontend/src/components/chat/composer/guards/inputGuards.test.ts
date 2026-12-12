import { describe, expect, it } from 'vitest';
import { micErrorMessage, shouldEscStop, lastUserText, shouldRecallLast } from './inputGuards';

describe('micErrorMessage (V3-10)', () => {
  it('explains how to allow a blocked microphone', () => {
    expect(micErrorMessage({ name: 'NotAllowedError' })).toMatch(/Allow it/);
    expect(micErrorMessage(new DOMException('x', 'NotAllowedError'))).toMatch(/blocked/);
  });
  it('covers missing and busy devices and unknown errors', () => {
    expect(micErrorMessage({ name: 'NotFoundError' })).toMatch(/No microphone/);
    expect(micErrorMessage({ name: 'NotReadableError' })).toMatch(/in use/);
    expect(micErrorMessage(new Error('boom'))).toMatch(/Could not start recording/);
  });
});

describe('shouldEscStop (T-313)', () => {
  // Node env: minimal element/document stand-ins.
  type El = { tagName: string; isContentEditable?: boolean; contains: (n: unknown) => boolean; closest: (s: string) => unknown };
  const body = { tagName: 'BODY' } as unknown as El;
  const el = (tagName: string, parent?: { contains: (n: unknown) => boolean }): El & { kids: unknown[] } => {
    const self: El & { kids: unknown[] } = { tagName, kids: [], contains: (n) => n === self || self.kids.includes(n), closest: () => null };
    void parent;
    return self;
  };
  const main = el('MAIN');
  const form = el('FORM');
  const ta = el('TEXTAREA');
  const msg = el('DIV');
  const other = el('INPUT');
  form.kids.push(ta);
  main.kids.push(form, ta, msg);
  (form as El).closest = () => main;
  const doc = (menu = false) => ({ body, documentElement: {}, querySelector: () => (menu ? {} : null) }) as unknown as Document;
  const base = { key: 'Escape', defaultPrevented: false, canStop: true, paneOpen: false, composerEl: form as unknown as Element, doc: doc() };
  const t = (x: unknown) => x as EventTarget;
  it('stops from the composer, the chat area and an unfocused page', () => {
    expect(shouldEscStop({ ...base, target: t(ta) })).toBe(true);
    expect(shouldEscStop({ ...base, target: t(msg) })).toBe(true);
    expect(shouldEscStop({ ...base, target: t(body) })).toBe(true);
  });
  it('yields to menus, panes, other fields and handled events', () => {
    expect(shouldEscStop({ ...base, target: t(other) })).toBe(false);
    expect(shouldEscStop({ ...base, target: t(ta), paneOpen: true })).toBe(false);
    expect(shouldEscStop({ ...base, target: t(ta), defaultPrevented: true })).toBe(false);
    expect(shouldEscStop({ ...base, target: t(ta), canStop: false })).toBe(false);
    expect(shouldEscStop({ ...base, key: 'Enter', target: t(ta) })).toBe(false);
    expect(shouldEscStop({ ...base, target: t(ta), doc: doc(true) })).toBe(false);
  });
});

describe('ArrowUp recall (T-313)', () => {
  const up = { key: 'ArrowUp', shiftKey: false, altKey: false, ctrlKey: false, metaKey: false };
  it('finds the newest non-empty user message', () => {
    expect(lastUserText([
      { from: 'user', versions: [{ content: 'first' }] },
      { from: 'assistant', versions: [{ content: 'a' }] },
      { from: 'user', versions: [{ content: 'second' }] },
      { from: 'assistant', versions: [{ content: 'b' }] },
    ])).toBe('second');
    expect(lastUserText([])).toBe('');
  });
  it('recalls only into an empty composer, without modifiers', () => {
    expect(shouldRecallLast(up, '', 'x')).toBe(true);
    expect(shouldRecallLast(up, 'typed', 'x')).toBe(false);
    expect(shouldRecallLast(up, '', '')).toBe(false);
    expect(shouldRecallLast({ ...up, shiftKey: true }, '', 'x')).toBe(false);
    expect(shouldRecallLast({ ...up, key: 'ArrowDown' }, '', 'x')).toBe(false);
  });
});
