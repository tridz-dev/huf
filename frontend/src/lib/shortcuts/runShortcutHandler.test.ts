import { describe, expect, it, vi } from 'vitest';
import { runShortcutHandler } from './useKeyboardShortcut';

function fakeEvent() {
  let prevented = false;
  return {
    preventDefault: vi.fn(() => {
      prevented = true;
    }),
    get defaultPrevented() {
      return prevented;
    },
  };
}

describe('runShortcutHandler', () => {
  it('lets the handler see the event before preventDefault', () => {
    const event = fakeEvent();
    let seenPrevented: boolean | undefined;
    runShortcutHandler(event, (e) => {
      seenPrevented = (e as unknown as { defaultPrevented: boolean }).defaultPrevented;
    });
    expect(seenPrevented).toBe(false);
    expect(event.preventDefault).toHaveBeenCalledTimes(1);
  });

  it('does not prevent the default when the handler returns false', () => {
    const event = fakeEvent();
    runShortcutHandler(event, () => false);
    expect(event.preventDefault).not.toHaveBeenCalled();
  });

  it('prevents the default when the handler returns true or nothing', () => {
    const a = fakeEvent();
    runShortcutHandler(a, () => true);
    expect(a.preventDefault).toHaveBeenCalledTimes(1);
    const b = fakeEvent();
    runShortcutHandler(b, () => undefined);
    expect(b.preventDefault).toHaveBeenCalledTimes(1);
  });
});
