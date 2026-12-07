import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('@/lib/frappe-sdk', () => ({ call: { get: vi.fn(), post: vi.fn() } }));
import { call } from '@/lib/frappe-sdk';
import { getDeskAiSettings, saveDeskAiSettings } from './deskAiSettingsApi';

const settings = {
  version: 1 as const,
  enabled: false,
  default_agent: null,
  allowed_actions: [],
  launcher_position: 'Bottom Right',
  launcher_style: 'Icon Only',
  voice_enabled: false,
};

describe('DeskAI settings API', () => {
  beforeEach(() => vi.clearAllMocks());

  it('reads settings and retains the server revision and cutover state', async () => {
    vi.mocked(call.get).mockResolvedValue({
      message: { settings, revision: 'rev-1', cutover_status: 'Not Required' },
    } as never);
    await expect(getDeskAiSettings()).resolves.toEqual({
      settings,
      revision: 'rev-1',
      cutover_status: 'Not Required',
    });
    expect(call.get).toHaveBeenCalledWith(
      'huf.ai.deskai.settings_api.get_settings',
    );
  });

  it('sends the current revision with the complete settings document', async () => {
    vi.mocked(call.post).mockResolvedValue({
      message: {
        settings,
        revision: 'rev-2',
        cutover_status: 'Suppression Verified',
      },
    } as never);
    await saveDeskAiSettings(settings, 'rev-1');
    const [, args] = vi.mocked(call.post).mock.calls[0];
    expect(call.post).toHaveBeenCalledWith(
      'huf.ai.deskai.settings_api.save_settings',
      expect.any(Object),
    );
    expect(JSON.parse(String(args?.payload))).toEqual({
      version: 1,
      expected_revision: 'rev-1',
      settings,
    });
  });

  it('rejects incomplete server responses', async () => {
    vi.mocked(call.get).mockResolvedValue({ message: { settings } } as never);
    await expect(getDeskAiSettings()).rejects.toThrow(
      'response was incomplete',
    );
  });
});
