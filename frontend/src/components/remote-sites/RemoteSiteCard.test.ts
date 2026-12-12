// @vitest-environment jsdom
import { describe, expect, it } from 'vitest';
import { compactSummary } from './RemoteSiteCard';
import type { AgentRemoteSite } from '@/services/remote-sites/remoteSitesApi';

const row = (o: Partial<AgentRemoteSite>): AgentRemoteSite => ({
  agent: 'A', agent_name: 'A', credential: 'C', enabled: 1, tool_mode: 'read_write', require_write_approval: 1,
  site: 'S', site_name: 'Shop', remote_user: 'bob@x.com', tier: 'data', tier_label: 'Data', revoked: 0, can_manage: 1, ...o,
});

describe('compactSummary', () => {
  it('writes clean sentences', () => {
    expect(compactSummary(row({}))).toBe('Shop as bob@x.com. Can read and change records. Asks for your approval first.');
    expect(compactSummary(row({ tool_mode: 'read_only', require_write_approval: 0 }))).toBe('Shop as bob@x.com. Can only read records.');
  });
  it('shows the key problem instead of the access text', () => {
    expect(compactSummary(row({ error_code: 'bad_key', friendly_message: 'The site did not accept this key.' }))).toBe('Shop as bob@x.com. The site did not accept this key.');
  });
});
