import { useState, useCallback, useEffect, useId } from 'react';
import { HelperText } from '@/components/decision/HelperText';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Label } from '@/components/ui/label';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { Plus, Trash2, AlertCircle } from 'lucide-react';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { validatePolicyDefinition } from '@/services/decision/decisionApi';

import type { PolicyDefinition, Question, StateBinding } from '@/components/decision/policyDefinition';
import { newQuestion } from '@/components/decision/policyDefinition';
import { FieldLabel, SectionHeader } from '@/components/decision/QuestionParts';
import { QuestionCard } from '@/components/decision/QuestionCard';

export {
  FALLBACK_ACTIONS,
  DEFAULT_FALLBACK_ACTION,
  newPolicyDefinition,
} from '@/components/decision/policyDefinition';
export type { PolicyDefinition } from '@/components/decision/policyDefinition';
import { FALLBACK_ACTIONS } from '@/components/decision/policyDefinition';


interface QuestionBuilderProps {
  value: PolicyDefinition;
  onChange: (value: PolicyDefinition) => void;
  readOnly?: boolean;
}


export function QuestionBuilder({
  value,
  onChange,
  readOnly = false,
}: QuestionBuilderProps) {
  const uid = useId();
  const [jsonText, setJsonText] = useState(JSON.stringify(value, null, 2));
  const [validationError, setValidationError] = useState<string | null>(null);
  const [isValidating, setIsValidating] = useState(false);

  // Debounce validation
  useEffect(() => {
    const timer = setTimeout(async () => {
      if (jsonText) {
        setIsValidating(true);
        try {
          const parsed = JSON.parse(jsonText);
          const result = await validatePolicyDefinition(parsed);
          if (!result.valid) {
            setValidationError(result.message || 'Invalid policy definition');
          } else {
            setValidationError(null);
          }
        } catch (err) {
          if (err instanceof SyntaxError) {
            setValidationError('Invalid JSON');
          } else {
            setValidationError('Validation error');
          }
        } finally {
          setIsValidating(false);
        }
      }
    }, 500);

    return () => clearTimeout(timer);
  }, [jsonText]);

  const handleJsonChange = useCallback((text: string) => {
    setJsonText(text);
    try {
      const parsed = JSON.parse(text);
      onChange(parsed as PolicyDefinition);
      setValidationError(null);
    } catch {
      // Don't update on invalid JSON until it's fixed
    }
  }, [onChange]);

  /** Every builder edit goes through here so the Raw JSON tab stays in sync. */
  const commit = useCallback(
    (updated: PolicyDefinition) => {
      onChange(updated);
      setJsonText(JSON.stringify(updated, null, 2));
    },
    [onChange]
  );

  const handleQuestionChange = useCallback(
    (index: number, updatedQuestion: Question) => {
      const newQuestions = [...value.questions];
      newQuestions[index] = updatedQuestion;
      commit({ ...value, questions: newQuestions });
    },
    [value, commit]
  );

  const handleAddQuestion = useCallback(() => {
    commit({ ...value, questions: [...value.questions, newQuestion(value.questions)] });
  }, [value, commit]);

  const handleRemoveQuestion = useCallback(
    (index: number) => {
      commit({ ...value, questions: value.questions.filter((_, i) => i !== index) });
    },
    [value, commit]
  );

  const handleAddStateBinding = useCallback(() => {
    commit({ ...value, state_bindings: [...(value.state_bindings || []), { name: '', path: '' }] });
  }, [value, commit]);

  const handleUpdateStateBinding = useCallback(
    (index: number, updatedBinding: StateBinding) => {
      const bindings = [...(value.state_bindings || [])];
      bindings[index] = updatedBinding;
      commit({ ...value, state_bindings: bindings });
    },
    [value, commit]
  );

  const handleRemoveStateBinding = useCallback(
    (index: number) => {
      commit({ ...value, state_bindings: (value.state_bindings || []).filter((_, i) => i !== index) });
    },
    [value, commit]
  );

  if (readOnly) {
    return (
      <div className="rounded border border-line p-3">
        <pre className="overflow-auto font-mono text-xs">{JSON.stringify(value, null, 2)}</pre>
      </div>
    );
  }

  const bindings = value.state_bindings || [];

  return (
    <Tabs defaultValue="builder" className="w-full">
      <TabsList variant="pill" size="compact" className="mb-3">
        <TabsTrigger value="builder" size="compact">Builder</TabsTrigger>
        <TabsTrigger value="json" size="compact">Raw JSON</TabsTrigger>
      </TabsList>

      <TabsContent value="builder" className="mt-0 space-y-4">
        {/* Questions */}
        <div className="space-y-2">
          <SectionHeader
            title={`Questions · ${value.questions.length}`}
            hint="Select picks one option, Judge answers yes/no, Score rates on a scale. The model answers every question in one call."
            action={
              <Button type="button" variant="ghost" size="sm" onClick={handleAddQuestion} className="gap-1">
                <Plus className="h-3.5 w-3.5" />
                Add question
              </Button>
            }
          />

          {value.questions.length === 0 ? (
            <Alert>
              <AlertCircle className="h-4 w-4" />
              <AlertDescription>At least one question is required.</AlertDescription>
            </Alert>
          ) : (
            <div className="space-y-2">
              {value.questions.map((question, index) => (
                <QuestionCard
                  key={index}
                  question={question}
                  onUpdate={(updated) => handleQuestionChange(index, updated)}
                  onRemove={() => handleRemoveQuestion(index)}
                />
              ))}
            </div>
          )}
        </div>

        {/* Behavior */}
        <div className="space-y-2 border-t border-line pt-3">
          <SectionHeader title="Behavior" />
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-[1fr_1fr_auto] sm:items-end">
            <div>
              <FieldLabel htmlFor={`${uid}-minconf`} hint="0-1. Below this, the call gates to 'uncertain'. Off = no gate. Needs a deployment with Supports Confidence on, or the run fails with an unsupported-capability error.">
                Min confidence
              </FieldLabel>
              <Input
                id={`${uid}-minconf`}
                size="sm"
                type="number"
                min="0"
                max="1"
                step="0.05"
                placeholder="Off"
                value={value.minimum_confidence ?? ''}
                onChange={(e) => {
                  const val = e.target.value ? parseFloat(e.target.value) : undefined;
                  commit({ ...value, minimum_confidence: val });
                }}
              />
            </div>

            <div>
              <FieldLabel htmlFor={`${uid}-fallback`} hint="Recorded on the call as the fallback action once every deployment in the failover chain has failed.">
                If the model fails
              </FieldLabel>
              <Select
                value={value.fallback_action || undefined}
                onValueChange={(val) => commit({ ...value, fallback_action: val })}
              >
                <SelectTrigger size="sm" id={`${uid}-fallback`}>
                  <SelectValue placeholder="Not set" />
                </SelectTrigger>
                <SelectContent>
                  {FALLBACK_ACTIONS.map((a) => (
                    <SelectItem key={a.value} value={a.value}>
                      {a.label}
                    </SelectItem>
                  ))}
                  {value.fallback_action &&
                    !FALLBACK_ACTIONS.some((a) => a.value === value.fallback_action) && (
                      <SelectItem value={value.fallback_action}>{value.fallback_action}</SelectItem>
                    )}
                </SelectContent>
              </Select>
            </div>

            <Label
              className="flex h-control-sm cursor-pointer items-center gap-2 text-xs text-ink"
              title="Keep the provider-visible state on the Decision Call record. Off by default."
            >
              <Checkbox
                checked={Boolean(value.store_state)}
                onCheckedChange={(checked) => commit({ ...value, store_state: checked === true })}
              />
              Store state
            </Label>
          </div>
        </div>

        {/* State bindings */}
        <div className="space-y-2 border-t border-line pt-3">
          <SectionHeader
            title="State bindings"
            hint="Which fields of the state are sent to the model: a name the model sees, and the JSON path it is read from."
            action={
              <Button type="button" variant="ghost" size="sm" onClick={handleAddStateBinding} className="gap-1">
                <Plus className="h-3.5 w-3.5" />
                Add binding
              </Button>
            }
          />

          {bindings.length === 0 ? (
            <HelperText tone="destructive">At least one state binding is required.</HelperText>
          ) : (
            <div className="space-y-1.5">
              <div className="grid grid-cols-[1fr_1fr_28px] gap-2 text-xs text-steel-soft">
                <span>Name</span>
                <span>Path</span>
                <span />
              </div>
              {bindings.map((binding, index) => (
                <div key={index} className="grid grid-cols-[1fr_1fr_28px] items-center gap-2">
                  <Input
                    size="sm"
                    placeholder="request"
                    aria-label={`Binding ${index + 1} name`}
                    value={binding.name}
                    onChange={(e) => handleUpdateStateBinding(index, { ...binding, name: e.target.value })}
                  />
                  <Input
                    size="sm"
                    placeholder="input.request"
                    aria-label={`Binding ${index + 1} path`}
                    className="font-mono"
                    value={binding.path}
                    onChange={(e) => handleUpdateStateBinding(index, { ...binding, path: e.target.value })}
                  />
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon-sm"
                    onClick={() => handleRemoveStateBinding(index)}
                    aria-label={`Remove binding ${index + 1}`}
                    title="Remove binding"
                    className="text-steel hover:text-destructive"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </Button>
                </div>
              ))}
            </div>
          )}
        </div>
      </TabsContent>

      <TabsContent value="json" className="mt-0 space-y-2">
        {validationError && (
          <Alert variant="destructive">
            <AlertCircle className="h-4 w-4" />
            <AlertDescription>{validationError}</AlertDescription>
          </Alert>
        )}
        <Textarea
          aria-label="Policy definition JSON"
          value={jsonText}
          onChange={(e) => handleJsonChange(e.target.value)}
          className="font-mono text-xs"
          rows={18}
          disabled={isValidating}
        />
        <HelperText>
          {isValidating ? 'Validating…' : 'Edits here update the builder as you type.'}
        </HelperText>
      </TabsContent>
    </Tabs>
  );
}
