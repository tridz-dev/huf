import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { formatSiteTime, setSiteTimezoneForTests } from '@/lib/serverTime';
import { relativeTime } from '@/components/decision/policy/versionFormat';

// A version published seconds ago must read "Just now" whatever zone the browser or the site is in.
describe('relative time of a just-published version', () => {
  const realTz = process.env.TZ;
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-12-04T09:30:20Z'));
  });
  afterEach(() => {
    vi.useRealTimers();
    setSiteTimezoneForTests(null);
    if (realTz === undefined) delete process.env.TZ;
    else process.env.TZ = realTz;
  });

  it.each(['America/Los_Angeles', 'Pacific/Auckland', 'UTC'])(
    'reads a site-time (Asia/Kolkata) timestamp correctly with the system zone %s',
    (systemZone) => {
      process.env.TZ = systemZone;
      setSiteTimezoneForTests('Asia/Kolkata');
      // 15:00:00 in Kolkata is 09:30:00 UTC, 20 seconds before "now".
      expect(relativeTime('2026-12-04 15:00:00').text).toBe('Just now');
    }
  );

  it('does not show "5 hours ago" for a UTC-stamped value read in the site zone', () => {
    process.env.TZ = 'America/Los_Angeles';
    setSiteTimezoneForTests('Asia/Kolkata');
    expect(relativeTime('2026-12-04T09:30:00Z').text).toBe('Just now');
  });
});

describe('formatSiteTime', () => {
  afterEach(() => setSiteTimezoneForTests(null));

  it.each(['America/Los_Angeles', 'UTC'])('shows the site clock, not the browser clock (browser %s)', (browserZone) => {
    const prev = process.env.TZ;
    process.env.TZ = browserZone;
    setSiteTimezoneForTests('Asia/Kolkata');
    expect(formatSiteTime('2026-12-04 22:46:17', { timeStyle: 'medium' })).toBe('10:46:17 PM');
    expect(formatSiteTime('2026-12-04T17:16:17Z', { timeStyle: 'medium' })).toBe('10:46:17 PM');
    if (prev === undefined) delete process.env.TZ;
    else process.env.TZ = prev;
  });

  it('labels the default rendering with the site zone abbreviation', () => {
    setSiteTimezoneForTests('Asia/Kolkata');
    expect(formatSiteTime('2026-12-04T17:16:17Z')).toBe('Dec 4, 2026, 10:46 PM GMT+5:30');
    expect(formatSiteTime('2026-12-04 22:46:17')).toBe('Dec 4, 2026, 10:46 PM GMT+5:30');
  });

  it('returns an empty string for a missing value', () => {
    expect(formatSiteTime(null)).toBe('');
  });
});
