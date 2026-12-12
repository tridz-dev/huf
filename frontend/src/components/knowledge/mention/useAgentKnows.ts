import { useEffect, useState } from 'react';
import { getAgentKnownSources, type KnownSource } from '@/services/knowledge/agentKnownSourcesApi';

export type { KnownSource } from '@/services/knowledge/agentKnownSourcesApi';
const EMPTY_SOURCES: KnownSource[] = [];

export function useAgentKnows(agent: string | undefined): KnownSource[] {
  const [result, setResult] = useState<{ agent: string; sources: KnownSource[] }>();
  useEffect(() => {
    setResult(undefined);
    if (!agent) return;
    let active = true;
    getAgentKnownSources(agent).then(
      (sources) => { if (active) setResult({ agent, sources }); },
      () => { /* Knowledge suggestions are optional. */ },
    );
    return () => { active = false; };
  }, [agent]);

  return result && result.agent === agent ? result.sources : EMPTY_SOURCES;
}
