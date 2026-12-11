/**
 * Count fields the backend adds next to every eval percentage (see the metric definitions at the top
 * of `huf/ai/decision/evaluation/metrics.py`). They are optional because runs stored before the counts
 * were added do not carry them. Merged into the service types here until the service owner promotes them.
 */
declare module '@/services/decision/decisionEvalApi' {
  interface EvalDeploymentMetrics {
    n_answered?: number;
    n_abstained?: number;
    n_errored?: number;
    n_correct?: number;
    weight_total?: number;
    accuracy_unweighted?: number | null;
    answered_accuracy?: number | null;
  }
  interface EvalQuestionMetrics {
    n_answered?: number;
    n_unanswered?: number;
    n_correct?: number;
    n_scored?: number;
    /** Answers the call gave but left undecided (an abstention, never correct, no confidence). */
    n_undecided?: number;
    /** Answered cases minus undecided ones. */
    n_decided?: number;
    /** Correct / n_decided. */
    answered_accuracy?: number | null;
    /** n_decided / n. */
    answered_rate?: number | null;
    undecided_rate?: number | null;
    /** Cases whose call failed for this question. answered + undecided + errored == n. */
    n_errored?: number;
    error_rate?: number | null;
    /** Calibration scoped to this question only (absent on runs computed by an older version). */
    calibration?: EvalCalibration;
  }
  interface EvalPerQuestionResult {
    abstained?: boolean;
  }
  interface EvalCalibration {
    n_points?: number;
    n_cases?: number;
    n_undecided_excluded?: number;
  }
  interface EvalSetSummary {
    last_n_correct?: number | null;
    last_n_cases?: number | null;
  }
  interface EvalTrendPoint {
    n_correct?: number | null;
    n_cases?: number | null;
  }
}

export {};
