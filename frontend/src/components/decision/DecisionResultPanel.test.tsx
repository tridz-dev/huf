// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { DecisionResultPanel, describeAnswer, formatAnswerValue, formatLatency, isEmptyState, presentAnswer, provenanceValue } from './DecisionResultPanel';

describe('formatAnswerValue', () => {
  it('reads a judge probability as yes / no / undecided', () => {
    expect(formatAnswerValue({ kind: 'judge', value: 0.9 })).toEqual({ text: 'Yes', hint: '90% likely yes' });
    expect(formatAnswerValue({ kind: 'judge', value: 0.1 }).text).toBe('No');
    expect(formatAnswerValue({ kind: 'judge', value: 0.5 }).text).toBe('Undecided');
  });
  it('passes select values through', () => {
    expect(formatAnswerValue({ kind: 'select', value: 'billing' })).toEqual({ text: 'billing' });
  });
});

describe('provenanceValue', () => {
  it('falls back, then says not reported', () => {
    expect(provenanceValue('', 'fake')).toBe('fake');
    expect(provenanceValue(undefined, null)).toBe('Not reported by this model');
  });
});

describe('DecisionResultPanel', () => {
  it('shows real provenance instead of dashes', () => {
    const result = {
      status: 'success',
      decision_call: null,
      response: {
        status: 'success',
        answers: { is_urgent: { question_id: 'is_urgent', kind: 'judge', value: 0.5, probabilities: null, confidence: 1 } },
        identity: { provider: '', deployment: '', provider_model_id: '' },
        backend_adapter: 'fake',
        resolved_model: 'qa-fake',
        gate_result: 'accepted',
        deployment_fallback_chain: [],
        deployment_fallback_count: 0,
        usage: {},
      },
    } as never;
    render(<DecisionResultPanel running={false} result={result} isAdmin={false} />);
    expect(screen.getByText('Undecided')).toBeTruthy();
    expect(screen.getByText('100% confident')).toBeTruthy();
    expect(screen.queryByText('-')).toBeNull();
    expect(screen.getByText('qa-fake')).toBeTruthy();
  });
});

describe('answerPresentation', () => {
  it('reads a judge answer the same way everywhere', () => {
    expect(describeAnswer({ kind: 'judge', value: 0.5, confidence: 1 })).toBe('Undecided (50% likely yes, 100% confident)');
    expect(describeAnswer({ value: 0.5, confidence: 1 })).toBe('Undecided (50% likely yes, 100% confident)');
    expect(describeAnswer({ kind: 'judge', value: 0.9, confidence: null })).toBe('Yes (90% likely yes, confidence not reported)');
  });
  it('never invents a confidence', () => {
    expect(presentAnswer({ kind: 'select', value: 'billing', confidence: null }).confidence).toBeNull();
    expect(describeAnswer({ kind: 'select', value: 'billing' })).toBe('billing (confidence not reported)');
  });
  it('rounds latency and detects an empty state', () => {
    expect(formatLatency(0.408706022)).toBe('0.4 ms');
    expect(formatLatency(123.6)).toBe('124 ms');
    expect(formatLatency(null)).toBeNull();
    expect(isEmptyState(' {} ')).toBe(true);
    expect(isEmptyState('{"a":1}')).toBe(false);
  });
});
