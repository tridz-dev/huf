// @vitest-environment jsdom
import { describe, expect, it } from 'vitest';
import { mapAgentDocToFormValues } from './agentFormModel';
import { agentFormSchema } from '../types';
import type { AgentDoc } from '@/types/agent.types';

describe('agentFormSchema limits and plan rows', () => {
  const base = { ...mapAgentDocToFormValues({}), agent_name: 'a', instructions: 'x', provider: 'p', model: 'm' };
  it.each([['history_limit', -3], ['history_limit', 999999], ['max_turns', -1], ['max_context_chars', 1.5]])('rejects %s=%s', (field, value) => {
    expect(agentFormSchema.safeParse({ ...base, [field]: value }).success).toBe(false);
  });
  it.each([['history_limit', 0], ['max_knowledge_tokens', 0], ['max_turns', 0], ['max_context_chars', 0], ['max_turns', 150]])('accepts %s=%s (0 means default; the site ceiling is enforced server-side)', (field, value) => {
    expect(agentFormSchema.safeParse({ ...base, [field]: value }).success).toBe(true);
  });
  it('a stored agent with 0 limits still validates after load', () => {
    const v = mapAgentDocToFormValues({ history_limit: 0, max_turns: 0, max_knowledge_tokens: 0, max_context_chars: 0 } as Partial<AgentDoc>);
    expect(agentFormSchema.safeParse({ ...v, agent_name: 'a', instructions: 'x', provider: 'p', model: 'm' }).success).toBe(true);
  });
  it('accepts sane limits', () => {
    expect(agentFormSchema.safeParse({ ...base, history_limit: 20, max_turns: 10 }).success).toBe(true);
  });
  it('tolerates a null output_ref on a plan row', () => {
    const r = agentFormSchema.safeParse({ ...base, default_plan: [{ step_index: 1, instruction: 'a', output_ref: null }] });
    expect(r.success).toBe(true);
    if (r.success) expect(r.data.default_plan[0].output_ref).toBe('');
  });
});

describe('mapAgentDocToFormValues template normalisation', () => {
  it('Local mode has no template or version; 0 becomes undefined', () => {
    const v = mapAgentDocToFormValues({ prompt_mode: 'Local', template_version_at_attach: 0, summary_prompt_mode: 'Local', summary_template_version_at_attach: 0 } as Partial<AgentDoc>);
    expect(v.template_version_at_attach).toBeUndefined();
    expect(v.summary_template_version_at_attach).toBeUndefined();
    expect(v.agent_prompt).toBe('');
  });
  it('Template mode keeps a real version, drops 0', () => {
    const v = mapAgentDocToFormValues({ prompt_mode: 'Template', agent_prompt: 'P', template_version_at_attach: 3, summary_prompt_mode: 'Template', summary_prompt_template: 'S', summary_template_version_at_attach: 0 } as Partial<AgentDoc>);
    expect(v.template_version_at_attach).toBe(3);
    expect(v.summary_template_version_at_attach).toBeUndefined();
  });
});
