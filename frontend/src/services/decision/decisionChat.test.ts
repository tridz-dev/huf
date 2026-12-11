import { describe, expect, it } from 'vitest';
import {
  decisionAnswerLabel,
  decisionCallPath,
  decisionTraceFromResult,
  formatDecisionLatency,
  isDecisionToolName,
  isDecisionTrace,
} from './decisionChat';
import type { DecisionTrace } from '@/types/decision.types';

const answeredTrace: DecisionTrace = {
  decision_call: 'DC-0001',
  policy: 'route-ticket',
  policy_version: 3,
  surface: 'agent_tool',
  mode: 'enforce',
  outcome: 'answered',
  answers: [{ question: 'q1', value: 'billing', confidence: 0.91 }],
  deployment: 'clef-flash-prod',
  latency_ms: 84,
  cost: 0.00012,
  error_code: null,
};

const withOutcome = (outcome: DecisionTrace['outcome'], answers: DecisionTrace['answers'] = []): DecisionTrace => ({
  ...answeredTrace,
  outcome,
  answers,
  error_code: outcome === 'error' ? 'timeout' : null,
});

describe('decisionTraceFromResult', () => {
  it('reads the trace from an object result', () => {
    expect(decisionTraceFromResult({ decision_trace: answeredTrace })).toEqual(answeredTrace);
  });

  it('reads the trace from a JSON string and the socket wrapper', () => {
    const json = JSON.stringify({ decision_trace: answeredTrace });
    expect(decisionTraceFromResult(json)).toEqual(answeredTrace);
    expect(decisionTraceFromResult({ output: json })).toEqual(answeredTrace);
  });

  it('returns null when there is no trace or the trace is malformed', () => {
    expect(decisionTraceFromResult({ ok: true })).toBeNull();
    expect(decisionTraceFromResult('not json')).toBeNull();
    expect(decisionTraceFromResult({ decision_trace: { policy: 'x' } })).toBeNull();
    expect(decisionTraceFromResult({ decision_trace: { ...answeredTrace, outcome: 'unknown' } })).toBeNull();
    expect(decisionTraceFromResult(undefined)).toBeNull();
  });

  it('accepts each of the four outcomes', () => {
    for (const outcome of ['answered', 'abstained', 'error', 'blocked'] as const) {
      expect(isDecisionTrace(withOutcome(outcome))).toBe(true);
    }
  });
});

describe('labels and paths', () => {
  it('uses the first answer for answered traces and the outcome otherwise', () => {
    expect(decisionAnswerLabel(answeredTrace)).toBe('billing');
    expect(decisionAnswerLabel(withOutcome('answered', [{ question: 'q', value: { tier: 2 }, confidence: 0.5 }]))).toBe('{"tier":2}');
    expect(decisionAnswerLabel(withOutcome('abstained'))).toBe('Abstained');
    expect(decisionAnswerLabel(withOutcome('blocked'))).toBe('Blocked');
    expect(decisionAnswerLabel(withOutcome('error'))).toBe('Error');
  });

  it('formats latency and links to the decision call record', () => {
    expect(formatDecisionLatency(84)).toBe('84 ms');
    expect(formatDecisionLatency(1250)).toBe('1.3 s');
    expect(formatDecisionLatency(-1)).toBe('');
    expect(decisionCallPath('DC-0001')).toBe('/executions/decisions/DC-0001');
  });

  it('recognises the decide tool by name', () => {
    expect(isDecisionToolName('decide_tool')).toBe(true);
    expect(isDecisionToolName('knowledge_search_tool')).toBe(false);
    expect(isDecisionToolName(undefined)).toBe(false);
  });
});
