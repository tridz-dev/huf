// @vitest-environment jsdom
import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { HANDLED_ERROR_CODES, errorTitle } from '@/components/remote-sites/wizardErrors';
import { defaultKeyLabel } from '@/components/remote-sites/KeyStep';
import { probeFromSaved } from '@/components/remote-sites/ResultStep';
import { canRemoveSite, lastCheckedText, revokeConfirmText, siteBadgeRedundant, unbindFailedText } from './RemoteSitesManagePage';

describe('errorTitle', () => {
  it('blames the address, not the key, for network codes', () => {
    for (const c of ['dns_error', 'unreachable', 'ssrf_blocked', 'tls_error', 'timeout', 'not_frappe']) {
      expect(errorTitle(c)).toBe('We cannot reach this site');
    }
  });
  it('blames the key only for key codes', () => {
    for (const c of ['bad_key', 'no_mcp_access', 'builder']) expect(errorTitle(c)).toBe('This key cannot be used');
    expect(errorTitle('label_exists')).toBe('That name is already used');
  });
});

describe('defaultKeyLabel', () => {
  it('uses the host and numbers later keys', () => {
    expect(defaultKeyLabel({ site_url: 'https://erp.example.com' }, 1)).toBe('erp.example.com key');
    expect(defaultKeyLabel({ site_url: 'https://erp.example.com' }, 3)).toBe('erp.example.com key 3');
  });
});

describe('siteBadgeRedundant', () => {
  const site = (credentials: unknown[], status = 'Error') => ({ status, credentials }) as never;
  it('hides the site badge when its only key already shows the problem', () => {
    expect(siteBadgeRedundant(site([{ revoked: 0, error_code: 'bad_key' }]))).toBe(true);
    expect(siteBadgeRedundant(site([{ revoked: 0, error_code: 'bad_key' }, { revoked: 0, error_code: '' }]))).toBe(false);
    expect(siteBadgeRedundant(site([]))).toBe(false);
  });
});

describe('canRemoveSite', () => {
  const site = (credentials: unknown[]) => ({ credentials }) as never;
  it('allows removal only when no key is live', () => {
    expect(canRemoveSite(site([]))).toBe(true);
    expect(canRemoveSite(site([{ revoked: 1 }, { revoked: 1 }]))).toBe(true);
    expect(canRemoveSite(site([{ revoked: 1 }, { revoked: 0 }]))).toBe(false);
  });
});

describe('backend error codes', () => {
  const src = readFileSync(resolve(__dirname, '../../../../huf/ai/remote_site/api_support.py'), 'utf8');
  const block = src.slice(src.indexOf('FRIENDLY_MESSAGES = {'), src.indexOf('UNKNOWN_MESSAGE'));
  const backend = [...block.matchAll(/^\t"([a-z_]+)":/gm)].map((m) => m[1]).concat('unknown_adapter');

  it('finds the backend codes', () => {
    expect(backend.length).toBeGreaterThan(12);
  });
  it('maps every backend code to a place and a title', () => {
    for (const code of backend) {
      expect(HANDLED_ERROR_CODES, code).toContain(code);
      expect(errorTitle(code).length).toBeGreaterThan(0);
    }
  });
  it('treats builder_blocked as a key problem with the limited-user link', () => {
    expect(errorTitle('builder_blocked')).toBe('This key cannot be used');
  });
});

describe('probeFromSaved', () => {
  const saved = { stored: 1, tier: 'data', tier_label: 'Data', bindable: true, error_code: '', friendly_message: '', remote_user: 'u', remote_roles: ['A'], reasons: [], readable_doctypes: ['ToDo'], writable_doctypes: [] } as never;
  it('reuses a good save result', () => {
    expect(probeFromSaved(saved)?.readable_doctypes).toEqual(['ToDo']);
  });
  it('asks the site when the save result is not a full check', () => {
    expect(probeFromSaved({ ...(saved as object), stored: 0 } as never)).toBeNull();
    expect(probeFromSaved({ ...(saved as object), tier: '' } as never)).toBeNull();
  });
});

describe('revoke copy', () => {
  it('names the agents and says the key still works on the site', () => {
    expect(revokeConfirmText(['Sales', 'Ops'])).toBe(
      'Revoke this key? Huf deletes it and disconnects these agents: Sales, Ops. The key still works on your site until you generate new keys there.',
    );
    expect(revokeConfirmText([])).not.toContain('agents');
  });
  it('lists agents that could not be disconnected', () => {
    expect(unbindFailedText(['Sales'])).toContain('Sales');
  });
});

describe('lastCheckedText', () => {
  const now = Date.parse('2026-12-12T10:00:00Z');
  it('reads as relative text', () => {
    expect(lastCheckedText('2026-12-12 09:59:40', now)).toBe('Checked just now');
    expect(lastCheckedText('2026-12-12 09:55:00', now)).toBe('Checked 5 minutes ago');
    expect(lastCheckedText('2026-12-12 07:00:00', now)).toBe('Checked 3 hours ago');
    expect(lastCheckedText('2026-12-10 10:00:00', now)).toBe('Checked 2 days ago');
  });
  it('handles missing and odd values', () => {
    expect(lastCheckedText('', now)).toBe('Not checked yet');
    expect(lastCheckedText('junk', now)).toBe('Last checked junk');
  });
});
