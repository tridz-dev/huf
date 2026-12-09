import { describe, expect, it } from 'vitest';
import {
  buildCsvTemplate,
  stateKeysFromBindings,
  describeDelta,
  formatCost,
  formatMetric,
  formatMs,
  formatPercent,
  safeParse,
  summarizeObject,
  toneForRunStatus,
} from '../evalFormat';

describe('evalFormat', () => {
  it('formats numbers and nulls', () => {
    expect(formatPercent(0.8333)).toBe('83.3%');
    expect(formatPercent(null)).toBe('–');
    expect(formatMs(84.4)).toBe('84 ms');
    expect(formatMs(1500)).toBe('1.50 s');
    expect(formatCost(0)).toBe('$0');
    expect(formatCost(0.00012)).toBe('$0.000120');
    expect(formatCost(1.5)).toBe('$1.5000');
    expect(formatMetric('mae', 0.12345)).toBe('0.123');
  });

  it('maps run status to tone', () => {
    expect(toneForRunStatus('Done')).toBe('ready');
    expect(toneForRunStatus('Running')).toBe('live');
    expect(toneForRunStatus('Failed')).toBe('error');
    expect(toneForRunStatus('Cancelled')).toBe('off');
    expect(toneForRunStatus('Queued')).toBe('neutral');
  });

  it('describes deltas with direction-aware tone', () => {
    expect(describeDelta('accuracy', 0.05)).toEqual({ text: '+5.0 pts', tone: 'ready' });
    expect(describeDelta('accuracy', -0.02)).toEqual({ text: '−2.0 pts', tone: 'error' });
    expect(describeDelta('p95_latency_ms', -40)).toEqual({ text: '−40 ms', tone: 'ready' });
    expect(describeDelta('total_cost', 0.5).tone).toBe('error');
    expect(describeDelta('accuracy', 0)).toEqual({ text: 'no change', tone: 'neutral' });
    expect(describeDelta('accuracy', null)).toEqual({ text: '–', tone: 'neutral' });
  });

  it('builds a CSV template from questions', () => {
    const csv = buildCsvTemplate({ route: 'select', urgent: 'judge', score: 'score' });
    expect(csv.split('\n')[0]).toBe('state.text,expected.route,expected.urgent,expected.score,tags,weight');
    expect(csv.split('\n')[1]).toContain('yes');
    expect(buildCsvTemplate({}).startsWith('state.text')).toBe(true);
  });

  it('uses the policy bindings as state columns', () => {
    const keys = stateKeysFromBindings([{ path: '$.ticket.subject' }, { path: 'state.ticket.body' }, { path: 'ticket.body' }]);
    expect(keys).toEqual(['ticket.subject', 'ticket.body']);
    const csv = buildCsvTemplate({ route: 'select' }, keys);
    expect(csv.split('\n')[0]).toBe('state.ticket.subject,state.ticket.body,expected.route,tags,weight');
    expect(csv.split('\n')[1].startsWith('"Example text","Example text",label')).toBe(true);
  });

  it('parses safely and summarises', () => {
    expect(safeParse('{"a":1}', {})).toEqual({ a: 1 });
    expect(safeParse('nope', { b: 2 })).toEqual({ b: 2 });
    expect(summarizeObject({ a: 1, b: 'x' })).toBe('a: 1, b: x');
    expect(summarizeObject({ long: 'x'.repeat(200) }, 20).length).toBe(20);
  });
});
