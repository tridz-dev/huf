import { useEffect, useMemo, useState } from 'react';
import { getSkill } from '@/services/skillApi';
import type { AgentSkillRow, SkillKnowledgeMode } from '@/types/skill.types';

export interface InheritedKnowledge {
  knowledgeSource: string;
  skill: string;
  skillLabel: string;
  mode: SkillKnowledgeMode;
}

/** Knowledge sources the agent gets through its skills: read-only here, edited on the skill. */
export function useInheritedKnowledge(skills: AgentSkillRow[], enabled = true) {
  const key = skills.map((s) => s.skill).sort().join('|');
  const [byskill, setBySkill] = useState<Record<string, InheritedKnowledge[]>>({});

  useEffect(() => {
    if (!enabled || !key) return;
    let cancelled = false;
    const missing = key.split('|').filter((s) => s && !(s in byskill));
    if (!missing.length) return;
    Promise.all(
      missing.map(async (name) => {
        try {
          const doc = await getSkill(name);
          const label = skills.find((s) => s.skill === name)?.skill_name || name;
          return [name, (doc.skill_knowledge || []).map((k) => ({
            knowledgeSource: k.knowledge_source, skill: name, skillLabel: label, mode: k.mode,
          }))] as const;
        } catch {
          return [name, [] as InheritedKnowledge[]] as const;
        }
      }),
    ).then((entries) => {
      if (!cancelled) setBySkill((cur) => ({ ...cur, ...Object.fromEntries(entries) }));
    });
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, enabled]);

  return useMemo(() => skills.flatMap((s) => byskill[s.skill] ?? []), [skills, byskill]);
}
