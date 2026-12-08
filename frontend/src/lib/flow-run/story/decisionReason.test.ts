import { expect, it } from 'vitest';
import type { FlowRunDetail } from '@/services/flowApi';
import { buildRunStory } from './runSteps';

it('never shows the raw decision_selected reason as a Why row', () => {
  const r = {
    flow_run_id: 'r1', flow_id: 'f', flow_name: 'Flow', flow_version: 1, mode: 'Normal', status: 'Success', trigger_type: 'Manual',
    current_node_id: 'd', hop_count: 0, waiting: {}, last_error: null, last_agent_run: null,
    started_at: '2026-10-29T17:15:00Z', completed_at: '2026-10-29T17:15:06Z', stale: false, can_mark_failed: false, stale_after_minutes: 15,
    context_json: { __node_outputs__: { d: { status: 'success', next_node_id: 'yes', reason: 'decision_selected' } } },
    node_labels: { d: 'Decide', yes: 'Urgent path' },
    step_meta: { d: { type: 'router.decision' } },
  } as unknown as FlowRunDetail;
  const step = buildRunStory(r, { titleOf: (id) => r.node_labels[id] ?? null }).steps[0];
  expect(step.sentence).toBe('Chose "Urgent path"');
  expect(JSON.stringify(step.facts ?? [])).not.toContain('decision_selected');
});
