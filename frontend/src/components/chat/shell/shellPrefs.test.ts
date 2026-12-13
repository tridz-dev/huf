import { beforeEach, describe, expect, it, vi } from 'vitest';
import {
  clearLastConversation,
  readLastConversation,
  readRailCollapsed,
  shouldRestoreLastConversation,
  writeLastConversation,
  writeRailCollapsed,
} from './shellPrefs';

function installStorage() {
  const data = new Map<string, string>();
  vi.stubGlobal('window', {
    localStorage: {
      getItem: (k: string) => data.get(k) ?? null,
      setItem: (k: string, v: string) => void data.set(k, v),
      removeItem: (k: string) => void data.delete(k),
    },
  });
}

describe('shellPrefs', () => {
  beforeEach(installStorage);

  it('round-trips the last conversation and clears only a matching id', () => {
    writeLastConversation('abc');
    expect(readLastConversation()).toBe('abc');
    clearLastConversation('other');
    expect(readLastConversation()).toBe('abc');
    clearLastConversation('abc');
    expect(readLastConversation()).toBeNull();
  });

  it('persists the rail collapse flag', () => {
    expect(readRailCollapsed()).toBe(false);
    writeRailCollapsed(true);
    expect(readRailCollapsed()).toBe(true);
    writeRailCollapsed(false);
    expect(readRailCollapsed()).toBe(false);
  });

  it('survives unavailable storage', () => {
    vi.stubGlobal('window', {
      localStorage: {
        getItem: () => {
          throw new Error('blocked');
        },
        setItem: () => {
          throw new Error('blocked');
        },
        removeItem: () => {
          throw new Error('blocked');
        },
      },
    });
    expect(readLastConversation()).toBeNull();
    expect(() => writeLastConversation('x')).not.toThrow();
  });
});

describe('shouldRestoreLastConversation', () => {
  it('restores only on a bare /chat with a stored id', () => {
    expect(shouldRestoreLastConversation(undefined, '', 'abc')).toBe(true);
    expect(shouldRestoreLastConversation(undefined, '?agent=Sales', 'abc')).toBe(false);
    expect(shouldRestoreLastConversation('new', '', 'abc')).toBe(false);
    expect(shouldRestoreLastConversation(undefined, '', null)).toBe(false);
  });
});
