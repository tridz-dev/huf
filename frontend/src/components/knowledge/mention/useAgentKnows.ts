import { useEffect, useState } from 'react';
import { getAgent } from '@/services/agentApi';
import { getSkill } from '@/services/skillApi';

export interface KnownSource { name: string; mode: 'Mandatory' | 'Optional'; via?: string }

const cache = new Map<string, Promise<KnownSource[]>>();

async function load(agent: string): Promise<KnownSource[]> {
  const doc = await getAgent(agent);
  const own: KnownSource[] = (doc.agent_knowledge ?? [])
    .filter((k) => k.enabled !== 0 && k.knowledge_source)
    .map((k) => ({ name: k.knowledge_source, mode: k.mode }));
  const inherited = await Promise.all((doc.agent_skill ?? []).map(async (row) => {
    try {
      const skill = await getSkill(row.skill);
      return (skill.skill_knowledge ?? []).map((k): KnownSource => ({ name: k.knowledge_source, mode: k.mode, via: row.skill }));
    } catch { return []; }
  }));
  const seen = new Set<string>();
  return [...own, ...inherited.flat()].filter((s) => (seen.has(s.name) ? false : (seen.add(s.name), true)));
}

/** The knowledge sources an agent can answer from (its own enabled links plus its skills'). Never throws. */
export function useAgentKnows(agent: string | undefined) {
  const [sources, setSources] = useState<KnownSource[]>([]);
  useEffect(() => {
    if (!agent) { setSources([]); return; }
    let cancelled = false;
    let p = cache.get(agent);
    if (!p) { p = load(agent).catch(() => []); cache.set(agent, p); }
    p.then((s) => { if (!cancelled) setSources(s); });
    return () => { cancelled = true; };
  }, [agent]);
  return sources;
}

/** Test/helper: drop cached agent sources (e.g. after the agent's links change). */
export function resetAgentKnows() { cache.clear(); }
