import { call } from '@/lib/frappe-sdk';

const API = 'huf.ai.deskai.settings_api';

export interface DeskAiSettings {
  version: 1;
  enabled: boolean;
  default_agent: string | null;
  allowed_actions: string[];
  launcher_position: string;
  launcher_style: string;
  voice_enabled: boolean;
  max_approval_mode?: 'ask' | 'auto' | 'full';
}

export interface DeskAiSettingsResponse {
  settings: DeskAiSettings;
  revision: string;
  cutover_status: string;
}

export async function getDeskAiSettings(): Promise<DeskAiSettingsResponse> {
  const response = await call.get(`${API}.get_settings`);
  const result = response?.message as DeskAiSettingsResponse | undefined;
  if (!result?.settings || typeof result.revision !== 'string') {
    throw new Error('DeskAI settings response was incomplete');
  }
  return result;
}

export async function saveDeskAiSettings(
  settings: DeskAiSettings,
  expectedRevision: string,
): Promise<DeskAiSettingsResponse> {
  const response = await call.post(`${API}.save_settings`, {
    payload: JSON.stringify({
      version: 1,
      expected_revision: expectedRevision,
      settings,
    }),
  });
  const result = response?.message as DeskAiSettingsResponse | undefined;
  if (!result?.settings || typeof result.revision !== 'string') {
    throw new Error('DeskAI settings save response was incomplete');
  }
  return result;
}
