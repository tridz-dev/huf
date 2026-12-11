import { call } from '@/lib/frappe-sdk';

export interface KnownSource {
  name: string;
  mode: 'Mandatory' | 'Optional';
  via?: string;
}

export async function getAgentKnownSources(agent: string): Promise<KnownSource[]> {
  const result = await call.get<{ message: KnownSource[] }>(
    'huf.ai.knowledge.api.agent_sources.get_agent_known_sources',
    { agent },
  );
  return result.message ?? [];
}
