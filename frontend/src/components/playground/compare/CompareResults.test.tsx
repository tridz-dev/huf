// @vitest-environment jsdom
import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { RunDecisionResult } from '@/services/decision/decisionApi';
import { MetricsComparison, ResultColumn } from './CompareResults';

const result = (over: Record<string, unknown> = {}, response: Record<string, unknown> | null = {}): RunDecisionResult =>
  ({
    status: 'success',
    response: response && {
      answers: { urgent: { question_id: 'urgent', kind: 'judge', value: 0.9, confidence: 0.8 } },
      deployment_fallback_chain: ['dep-a'],
      latency_ms: 120,
      usage: { input_tokens: 10, output_tokens: 5, cost: 0.0012 },
      ...response,
    },
    ...over,
  }) as unknown as RunDecisionResult;

describe('ResultColumn', () => {
  it('shows status, answers, deployment and metrics for a success', () => {
    render(<ResultColumn result={result()} />);
    expect(screen.getByText('success')).toBeVisible();
    expect(screen.getByText('urgent')).toBeVisible();
    expect(screen.getByText('Yes (90% likely yes, 80% confident)')).toBeVisible();
    expect(screen.getByText('dep-a')).toBeVisible();
    expect(screen.getByText('120 ms')).toBeVisible();
    expect(screen.getByText('15')).toBeVisible();
    expect(screen.getByText('$0.001200')).toBeVisible();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('prefers the identity deployment over the fallback chain', () => {
    render(<ResultColumn result={result({}, { identity: { deployment: 'dep-id' } })} />);
    expect(screen.getByText('dep-id')).toBeVisible();
    expect(screen.queryByText('dep-a')).toBeNull();
  });

  it('says so when the model reports no deployment and no latency', () => {
    render(
      <ResultColumn
        result={result({}, { deployment_fallback_chain: [], latency_ms: undefined, usage: undefined })}
      />,
    );
    expect(screen.getByText('Not reported by this model')).toBeVisible();
    expect(screen.getByText('Not reported')).toBeVisible();
    // Missing usage renders zero, never NaN.
    expect(screen.getByText('$0.000000')).toBeVisible();
    expect(screen.queryByText(/NaN/)).toBeNull();
  });

  it('renders a failure with the error code in a destructive alert', () => {
    render(<ResultColumn result={result({ status: 'error' }, { error_code: 'POLICY_INVALID' })} />);
    expect(screen.getByText('error')).toBeVisible();
    expect(screen.getByRole('alert')).toHaveTextContent('Error: POLICY_INVALID');
  });

  it('falls back to the status when a failure carries no error code', () => {
    render(<ResultColumn result={result({ status: 'timeout' }, null)} />);
    expect(screen.getByRole('alert')).toHaveTextContent('Status: timeout');
    // No response: no answers/metrics sections.
    expect(screen.queryByText('Answers')).toBeNull();
    expect(screen.queryByText('Metrics')).toBeNull();
  });

  it('renders no answer rows for an empty answers map', () => {
    render(<ResultColumn result={result({}, { answers: {} })} />);
    expect(screen.getByText('Answers')).toBeVisible();
    expect(screen.queryByText('urgent')).toBeNull();
  });
});

describe('MetricsComparison', () => {
  const row = (label: string) => screen.getByText(label).parentElement as HTMLElement;

  it('labels the sides by deployment and shows rounded latency, tokens and cost', () => {
    render(
      <MetricsComparison
        result1={result({}, { latency_ms: 100.4 })}
        result2={result({}, { deployment_fallback_chain: ['dep-b'], latency_ms: 150.6 })}
      />,
    );
    expect(screen.getByText('dep-a')).toBeVisible();
    expect(screen.getByText('dep-b')).toBeVisible();
    expect(within(row('Latency (ms)')).getByText('100')).toBeVisible();
    expect(within(row('Latency (ms)')).getByText(/^151/)).toBeVisible();
  });

  it('uses Left/Right when neither side reports a deployment', () => {
    render(
      <MetricsComparison
        result1={result({}, { deployment_fallback_chain: [] })}
        result2={result({}, { deployment_fallback_chain: [] })}
      />,
    );
    expect(screen.getByText('Left')).toBeVisible();
    expect(screen.getByText('Right')).toBeVisible();
  });

  it('marks a higher value as worse (up arrow, plus sign) and a lower one as better', () => {
    render(
      <MetricsComparison
        result1={result({}, { latency_ms: 100, usage: { input_tokens: 10, output_tokens: 0, cost: 0.002 } })}
        result2={result({}, { latency_ms: 150, usage: { input_tokens: 5, output_tokens: 0, cost: 0.002 } })}
      />,
    );
    expect(within(row('Latency (ms)')).getByText('+50% ⬆')).toBeVisible();
    expect(within(row('Tokens')).getByText('-50% ⬇')).toBeVisible();
    // Equal costs: no delta.
    expect(within(row('Cost')).getByText('—')).toBeVisible();
  });

  it('shows a dash instead of dividing by a zero baseline', () => {
    render(
      <MetricsComparison
        result1={result({}, { latency_ms: 0, usage: undefined })}
        result2={result({}, { latency_ms: 80, usage: { input_tokens: 4, output_tokens: 0, cost: 0.5 } })}
      />,
    );
    expect(within(row('Latency (ms)')).getByText('—')).toBeVisible();
    expect(within(row('Tokens')).getByText('—')).toBeVisible();
    expect(within(row('Cost')).getByText('—')).toBeVisible();
    expect(screen.queryByText(/Infinity|NaN/)).toBeNull();
  });

  it('copes with two results that have no response at all', () => {
    render(<MetricsComparison result1={result({ status: 'error' }, null)} result2={result({ status: 'error' }, null)} />);
    expect(within(row('Latency (ms)')).getAllByText(/^0/).length).toBeGreaterThan(0);
    expect(screen.queryByText(/NaN/)).toBeNull();
  });
});
