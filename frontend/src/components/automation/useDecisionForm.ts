import { useState } from 'react';
import type { Automation } from '@/types/automation.types';

export type DecisionOnFailure = 'Skip' | 'Mark Error' | 'Set Fallback Value';

/** Decision-action form state for the Automation form, gated by decision_runtime_enabled. */
export function useDecisionForm() {
  const [policy, setPolicy] = useState('');
  const [stateTemplate, setStateTemplate] = useState('');
  const [outputField, setOutputField] = useState('');
  const [outputMap, setOutputMap] = useState<Record<string, string>>({});
  const [onFailure, setOnFailure] = useState<string>('Skip');
  const [fallbackValue, setFallbackValue] = useState('');
  const [runtimeEnabled, setRuntimeEnabled] = useState(true);

  const load = (doc: Automation) => {
    setPolicy(doc.decision_policy || '');
    setStateTemplate(doc.decision_state_template || '');
    setOutputField(doc.decision_output_field || '');
    setOutputMap(
      typeof doc.decision_output_map === 'string'
        ? (JSON.parse(doc.decision_output_map || '{}') as Record<string, string>)
        : doc.decision_output_map || {}
    );
    setOnFailure(doc.decision_on_failure || 'Skip');
    setFallbackValue(doc.decision_fallback_value || '');
  };

  const validate = (): string | null => {
    if (!policy) return 'Select a Decision Policy.';
    if (!outputField.trim()) return 'Output Field is required.';
    return null;
  };

  /** Payload fields; all undefined unless the action type is Decision. */
  const payload = (actionType: string) => {
    const on = actionType === 'Decision';
    return {
      decision_policy: on && policy ? policy : undefined,
      decision_state_template: on && stateTemplate ? stateTemplate : undefined,
      decision_output_field: on && outputField ? outputField : undefined,
      decision_output_map: on ? outputMap : undefined,
      decision_on_failure: on ? (onFailure as DecisionOnFailure) : undefined,
      decision_fallback_value:
        on && onFailure === 'Set Fallback Value' && fallbackValue ? fallbackValue : undefined,
    };
  };

  return {
    policy, setPolicy, stateTemplate, setStateTemplate, outputField, setOutputField,
    onFailure, setOnFailure, fallbackValue, setFallbackValue,
    runtimeEnabled, setRuntimeEnabled, load, validate, payload,
  };
}

export type DecisionForm = ReturnType<typeof useDecisionForm>;
