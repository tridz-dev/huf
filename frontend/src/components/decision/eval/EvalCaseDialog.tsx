import { useEffect, useState } from 'react';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { NativeSelect } from '@/components/ui/select';
import { Textarea } from '@/components/ui/textarea';
import type { EvalCase, QuestionKind } from '@/services/decision/decisionEvalApi';
import { safeParse } from './evalFormat';

interface EvalCaseDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  initial: EvalCase | null;
  questions: Record<string, QuestionKind>;
  onSave: (value: EvalCase) => void;
}

function expectedToText(kind: QuestionKind, value: unknown): string {
  if (value === undefined || value === null) return '';
  if (kind === 'judge') return value === true || value === 'true' ? 'yes' : 'no';
  return String(value);
}

/** Add or edit one labelled case. One expected-answer input per policy question. */
export function EvalCaseDialog({ open, onOpenChange, initial, questions, onSave }: EvalCaseDialogProps) {
  const [state, setState] = useState('{}');
  const [candidates, setCandidates] = useState('');
  const [expected, setExpected] = useState<Record<string, string>>({});
  const [tags, setTags] = useState('');
  const [weight, setWeight] = useState('1');
  const [error, setError] = useState<string | null>(null);
  const questionIds = Object.keys(questions);

  useEffect(() => {
    if (!open) return;
    const parsed = safeParse<Record<string, unknown>>(initial?.expected_json, {});
    setState(initial?.state_json ? JSON.stringify(safeParse(initial.state_json, {}), null, 2) : '{\n  "text": ""\n}');
    setCandidates(initial?.candidates_json ?? '');
    setExpected(Object.fromEntries(questionIds.map((q) => [q, expectedToText(questions[q], parsed[q])])));
    setTags(initial?.tags ?? '');
    setWeight(String(initial?.weight ?? 1));
    setError(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, initial]);

  const submit = () => {
    let stateObj: unknown;
    try {
      stateObj = JSON.parse(state);
    } catch {
      setError('State must be valid JSON.');
      return;
    }
    if (!stateObj || typeof stateObj !== 'object' || Array.isArray(stateObj)) {
      setError('State must be a JSON object.');
      return;
    }
    if (candidates.trim()) {
      const list = safeParse<unknown>(candidates, null);
      if (!Array.isArray(list)) {
        setError('Candidates must be a JSON list, or left empty.');
        return;
      }
    }
    const labels: Record<string, unknown> = {};
    for (const q of questionIds) {
      const raw = (expected[q] ?? '').trim();
      if (!raw) continue;
      if (questions[q] === 'judge') labels[q] = raw === 'yes';
      else if (questions[q] === 'score' && raw !== '' && !Number.isNaN(Number(raw))) labels[q] = Number(raw);
      else labels[q] = raw;
    }
    if (Object.keys(labels).length === 0) {
      setError('Give the expected answer for at least one question.');
      return;
    }
    const weightNumber = Number(weight);
    if (Number.isNaN(weightNumber) || weightNumber < 0) {
      setError('Weight must be zero or more.');
      return;
    }
    onSave({
      ...initial,
      state_json: JSON.stringify(stateObj),
      candidates_json: candidates.trim() || '',
      expected_json: JSON.stringify(labels),
      tags: tags.trim(),
      weight: weightNumber,
    });
    onOpenChange(false);
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90vh] max-w-xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{initial ? 'Edit case' : 'Add case'}</DialogTitle>
          <DialogDescription>The input the policy sees, and the answer you expect.</DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          <div className="space-y-1.5">
            <Label htmlFor="case-state">State (JSON)</Label>
            <Textarea id="case-state" rows={5} className="font-mono text-meta" value={state} onChange={(e) => setState(e.target.value)} />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="case-candidates">Candidates (JSON list, optional)</Label>
            <Textarea
              id="case-candidates"
              rows={2}
              className="font-mono text-meta"
              value={candidates}
              onChange={(e) => setCandidates(e.target.value)}
              placeholder='[{"id": "billing", "description": "Billing"}]'
            />
          </div>
          <fieldset className="space-y-2">
            <legend className="text-ui-text font-medium text-ink">Expected answers</legend>
            {questionIds.length === 0 && <p className="text-meta text-steel">This policy has no published questions to label yet.</p>}
            {questionIds.map((q) => (
              <div key={q} className="grid items-center gap-2 sm:grid-cols-[10rem_1fr]">
                <Label htmlFor={`expected-${q}`} className="font-mono text-meta">
                  {q} <span className="text-steel">({questions[q]})</span>
                </Label>
                {questions[q] === 'judge' ? (
                  <NativeSelect id={`expected-${q}`} value={expected[q] ?? ''} onChange={(e) => setExpected({ ...expected, [q]: e.target.value })}>
                    <option value="">Not labelled</option>
                    <option value="yes">Yes</option>
                    <option value="no">No</option>
                  </NativeSelect>
                ) : (
                  <Input
                    id={`expected-${q}`}
                    value={expected[q] ?? ''}
                    onChange={(e) => setExpected({ ...expected, [q]: e.target.value })}
                    placeholder={questions[q] === 'score' ? 'A number or candidate id' : 'Option id'}
                  />
                )}
              </div>
            ))}
          </fieldset>
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="case-tags">Tags</Label>
              <Input id="case-tags" value={tags} onChange={(e) => setTags(e.target.value)} placeholder="vip, refund" />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="case-weight">Weight</Label>
              <Input id="case-weight" inputMode="decimal" value={weight} onChange={(e) => setWeight(e.target.value)} />
            </div>
          </div>
          {error && (
            <p role="alert" className="text-ui-text text-destructive">
              {error}
            </p>
          )}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button onClick={submit}>Save case</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
