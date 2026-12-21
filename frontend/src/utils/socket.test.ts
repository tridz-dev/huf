// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { buildSocketUrl, DEV_SOCKETIO_PORT } from './socket';

afterEach(() => {
  delete (window as unknown as { dev_server?: boolean }).dev_server;
  vi.unstubAllEnvs();
});

describe('buildSocketUrl', () => {
  it('keeps the default dev port when none is given (R1 L5)', () => {
    (window as unknown as { dev_server?: boolean }).dev_server = true;
    const url = buildSocketUrl({ siteName: 'site.test', protocol: 'http', host: 'localhost' });
    expect(url).toBe(`http://localhost:${DEV_SOCKETIO_PORT}/site.test`);
    expect(buildSocketUrl({ siteName: 'site.test', protocol: 'http', host: 'localhost', port: '9120' })).toBe('http://localhost:9120/site.test');
  });

  it('adds no dev port in production', () => {
    vi.stubEnv('DEV', false);
    const url = buildSocketUrl({ siteName: 'site.test', protocol: 'https', host: 'example.test' });
    expect(url).toBe('https://example.test/site.test');
  });
});
