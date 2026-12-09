// Shape of a decision policy definition and the helpers that build one.

export type QuestionKind = 'select' | 'judge' | 'score';

export interface Option {
  id: string;
  description: string;
}

export interface Question {
  id: string;
  kind: QuestionKind;
  instructions: string;
  options: Option[];
  allow_none?: boolean;
  positive_criteria?: string;
  negative_criteria?: string;
}

export interface StateBinding {
  name: string;
  path: string;
}

export interface PolicyDefinition {
  policy_id: string;
  questions: Question[];
  version?: string;
  minimum_confidence?: number;
  fallback_action?: string;
  store_state?: boolean;
  max_state_bytes?: number;
  required_modalities?: string[];
  state_bindings: StateBinding[];
}

/**
 * `fallback_action` is the label the runtime records on a call (`policy_fallback_action`)
 * once every deployment has failed -- it is the policy's answer to "if the model fails".
 * It is NOT consulted for low confidence: a below-threshold answer always gates to
 * `uncertain` (huf/ai/decision/gating.py), so there is no separate low-confidence action.
 */
export const FALLBACK_ACTIONS: { value: string; label: string }[] = [
  { value: 'fail_closed', label: 'Fail closed' },
  { value: 'uncertain', label: 'Return uncertain' },
  { value: 'review', label: 'Flag for review' },
];

export const DEFAULT_FALLBACK_ACTION = 'fail_closed';

export function uniqueQuestionId(questions: Question[]): string {
  const taken = new Set(questions.map((q) => q.id));
  let n = questions.length + 1;
  while (taken.has(`question_${n}`)) n += 1;
  return `question_${n}`;
}

export function newQuestion(existing: Question[]): Question {
  return {
    id: uniqueQuestionId(existing),
    kind: 'judge',
    instructions: '',
    options: [],
    positive_criteria: '',
    negative_criteria: '',
  };
}

/**
 * Starting definition for a new policy or ad-hoc run. Every behaviour field that has a
 * meaningful default is set explicitly, so what the form shows is what gets submitted.
 *
 * `minimum_confidence` is deliberately left unset (gate off): setting it makes the runtime
 * reject any deployment without `supports_confidence` (DECISION_UNSUPPORTED_CAPABILITY,
 * runtime._validate_capabilities), and that flag defaults to off on Decision Deployment.
 * The field renders "Off" for this state rather than an ambiguous blank.
 */
export function newPolicyDefinition(policyId: string): PolicyDefinition {
  return {
    policy_id: policyId,
    questions: [{ ...newQuestion([]), instructions: 'Describe what this question should decide.' }],
    state_bindings: [{ name: 'request', path: 'request' }],
    fallback_action: DEFAULT_FALLBACK_ACTION,
    store_state: false,
  };
}
