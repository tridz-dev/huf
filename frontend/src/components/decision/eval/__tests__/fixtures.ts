import type { EvalDeploymentMetrics, EvalRun } from '@/services/decision/decisionEvalApi';

export function metricsFixture(accuracy: number, overrides: Partial<EvalDeploymentMetrics> = {}): EvalDeploymentMetrics {
  return {
    n_cases: 4,
    accuracy,
    macro_f1: 0.5,
    mae: null,
    abstain_rate: 0,
    error_rate: 0.25,
    p50_latency_ms: 80,
    p95_latency_ms: 140,
    total_cost: 0.002,
    cost_per_correct: 0.001,
    per_question: {
      route: {
        type: 'select',
        n: 4,
        accuracy,
        macro_f1: 0.5,
        confusion: { billing: { billing: 2, sales: 1 }, sales: { sales: 1 } },
        per_label: {
          billing: { precision: 1, recall: 0.667, f1: 0.8, support: 3 },
          sales: { precision: 0.5, recall: 1, f1: 0.667, support: 1 },
        },
      },
    },
    calibration: {
      bins: [{ lo: 0.9, hi: 1, count: 4, mean_conf: 0.95, accuracy }],
      ece: 0.1,
      brier: 0.2,
    },
    ...overrides,
  };
}

export function runFixture(overrides: Partial<EvalRun> = {}): EvalRun {
  return {
    name: 'EVR-00001',
    eval_set: 'EVS-00001',
    policy: 'route-ticket',
    policy_version: 2,
    deployments: ['clef-flash', 'luna'],
    status: 'Done',
    started_at: null,
    finished_at: null,
    progress: { done: 8, total: 8 },
    error: null,
    set_changed: false,
    metrics: {
      deployments: ['clef-flash', 'luna'],
      by_deployment: { 'clef-flash': metricsFixture(0.75), luna: metricsFixture(0.5) },
    },
    cases: [
      { state: { text: 'refund' }, expected: { route: 'billing' }, candidates: null, tags: 'vip', weight: 1 },
      { state: { text: 'pricing' }, expected: { route: 'sales' }, candidates: null, tags: '', weight: 1 },
    ],
    results: [
      {
        case_idx: 0,
        deployment: 'clef-flash',
        outcome: 'answered',
        correct: true,
        failure_kind: null,
        score: 1,
        latency_ms: 80,
        cost: 0.0005,
        decision_call: 'DC-0001',
        error_code: null,
        answer: {},
        per_question: { route: { kind: 'select', expected: 'billing', actual: 'billing', confidence: 0.9, correct: true, abs_err: null } },
      },
      {
        case_idx: 1,
        deployment: 'clef-flash',
        outcome: 'answered',
        correct: false,
        failure_kind: 'wrong',
        score: 0,
        latency_ms: 90,
        cost: 0.0005,
        decision_call: 'DC-0002',
        error_code: null,
        answer: {},
        per_question: { route: { kind: 'select', expected: 'sales', actual: 'billing', confidence: 0.8, correct: false, abs_err: null } },
      },
      {
        case_idx: 0,
        deployment: 'luna',
        outcome: 'error',
        correct: false,
        failure_kind: 'error',
        score: 0,
        latency_ms: 10,
        cost: 0,
        decision_call: 'DC-0003',
        error_code: 'timeout',
        answer: {},
        per_question: { route: { kind: 'select', expected: 'billing', actual: null, confidence: null, correct: false, abs_err: null } },
      },
    ],
    ...overrides,
  };
}
