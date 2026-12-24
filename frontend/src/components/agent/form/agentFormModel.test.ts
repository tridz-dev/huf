// @vitest-environment jsdom
import { describe, expect, it } from 'vitest';
import { SECTION_FIELDS, formValuesToDoc, mapAgentDocToFormValues } from './agentFormModel';
import { agentFormSchema } from '../types';

describe('agentFormSchema limits and plan rows', () => {
  const base = { ...mapAgentDocToFormValues({}), agent_name: 'a', instructions: 'x', provider: 'p', model: 'm' };
  it.each([['history_limit', -3], ['history_limit', 999999], ['max_turns', -1], ['max_turns', 1000001]])('rejects %s=%s', (field, value) => {
    expect(agentFormSchema.safeParse({ ...base, [field]: value }).success).toBe(false);
  });
  it('accepts sane limits', () => {
    expect(agentFormSchema.safeParse({ ...base, history_limit: 20, max_turns: 10 }).success).toBe(true);
  });
  it('accepts 0 (doctype allows it; server treats it as default) and max_turns above 100', () => {
    for (const f of ['history_limit', 'max_knowledge_tokens', 'max_turns', 'max_context_chars']) {
      expect(agentFormSchema.safeParse({ ...base, [f]: 0 }).success).toBe(true);
    }
    expect(agentFormSchema.safeParse({ ...base, max_turns: 150 }).success).toBe(true);
  });
  it('tolerates a null output_ref on a plan row', () => {
    const r = agentFormSchema.safeParse({ ...base, default_plan: [{ step_index: 1, instruction: 'a', output_ref: null }] });
    expect(r.success).toBe(true);
    if (r.success) expect(r.data.default_plan[0].output_ref).toBe('');
  });
});
import type { AgentDoc } from '@/types/agent.types';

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

describe('allow_connected_computers', () => {
  it.each([0, 1] as const)('keeps %s from the document through the form', (value) => {
    const values = mapAgentDocToFormValues({ allow_connected_computers: value } as Partial<AgentDoc>);
    expect(values.allow_connected_computers).toBe(value === 1);
    expect(formValuesToDoc({ ...values, agent_name: 'a' } as Parameters<typeof formValuesToDoc>[0])).toMatchObject({ allow_connected_computers: value });
  });
  it('is saved with the permissions section', () => {
    expect(SECTION_FIELDS.permissions).toContain('allow_connected_computers');
  });
});
