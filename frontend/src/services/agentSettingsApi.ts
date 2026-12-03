import { db } from '@/lib/frappe-sdk';
import { handleFrappeError } from '@/lib/frappe-error';

const SETTING_DOCTYPE = 'Agent Settings';
const SETTING_NAME = 'Agent Settings';

export interface AgentSettingsDoc {
  name: string;
  default_provider?: string | null;
  default_model?: string | null;
  skill_destinations?: string | null;
  last_skill_scans?: string | null;
  decision_runtime_enabled?: number;
  decision_shadow_rate_per_minute?: number;
  /** 1 when Flows may run Python code in a sandbox (System Manager only; off by default). */
  allow_code_in_flows?: 0 | 1;
  /** 1 when Flows may run steps in parallel (same switch the server checks; off by default). */
  flow_parallel_enabled?: 0 | 1;
}

export async function getAgentSettings(): Promise<AgentSettingsDoc | undefined> {
  try {
    const doc = await db.getDoc(SETTING_DOCTYPE, SETTING_NAME);
    return doc as AgentSettingsDoc;
  } catch (error) {
    handleFrappeError(error, 'Error fetching Agent Settings');
  }
}

export async function updateAgentSettings(data: Partial<AgentSettingsDoc>): Promise<AgentSettingsDoc | undefined> {
  try {
    await db.updateDoc(SETTING_DOCTYPE, SETTING_NAME, data);
    const updated = await db.getDoc(SETTING_DOCTYPE, SETTING_NAME);
    return updated as AgentSettingsDoc;
  } catch (error) {
    handleFrappeError(error, 'Error saving Agent Settings');
  }
}
