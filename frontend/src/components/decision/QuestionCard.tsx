import type { Question, QuestionKind } from '@/components/decision/policyDefinition';
import { FieldLabel, compactTextarea } from '@/components/decision/QuestionParts';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Button } from '@/components/ui/button';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { useId } from 'react';
import { Plus, Trash2 } from 'lucide-react';

interface QuestionCardProps {
  question: Question;
  onUpdate: (updated: Question) => void;
  onRemove: () => void;
}

const KIND_HINT =
  'Select: choose one of the options. Judge: binary yes/no. Score: pick a level on the scale defined by the options.';

export function QuestionCard({ question, onUpdate, onRemove }: QuestionCardProps) {
  const uid = useId();
  const ids = {
    kind: `${uid}-kind`,
    id: `${uid}-id`,
    instructions: `${uid}-instructions`,
    yes: `${uid}-yes`,
    no: `${uid}-no`,
  };
  return (
    <div className="space-y-2 rounded border border-line bg-panel p-2.5">
      {/* Type · ID · remove */}
      <div className="grid grid-cols-[minmax(0,9rem)_minmax(0,1fr)_28px] items-end gap-2">
        <div>
          <FieldLabel hint={KIND_HINT} htmlFor={ids.kind}>Type</FieldLabel>
          <Select
            value={question.kind}
            onValueChange={(val) =>
              onUpdate({
                ...question,
                kind: val as QuestionKind,
                options:
                  val === 'judge'
                    ? []
                    : question.options.length === 0
                    ? [
                        { id: 'option1', description: '' },
                        { id: 'option2', description: '' },
                      ]
                    : question.options,
              })
            }
          >
            <SelectTrigger size="sm" id={ids.kind}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="select">Select</SelectItem>
              <SelectItem value="judge">Judge (yes/no)</SelectItem>
              <SelectItem value="score">Score</SelectItem>
            </SelectContent>
          </Select>
        </div>

        <div>
          <FieldLabel hint="Unique within the policy; answers are keyed by it." htmlFor={ids.id}>ID</FieldLabel>
          <Input
            id={ids.id}
            size="sm"
            className="font-mono"
            value={question.id}
            onChange={(e) => onUpdate({ ...question, id: e.target.value })}
          />
        </div>

        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          onClick={onRemove}
          aria-label="Remove question"
          title="Remove question"
          className="text-steel hover:text-destructive"
        >
          <Trash2 className="h-3.5 w-3.5" />
        </Button>
      </div>

      <div>
        <FieldLabel htmlFor={ids.instructions}>Instructions</FieldLabel>
        <Textarea
          id={ids.instructions}
          value={question.instructions}
          onChange={(e) => onUpdate({ ...question, instructions: e.target.value })}
          className={compactTextarea}
          rows={2}
          placeholder="What should the model decide?"
        />
      </div>

      {question.kind === 'judge' && (
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
          <div>
            <FieldLabel hint="What must be true for a yes answer." htmlFor={ids.yes}>Yes when</FieldLabel>
            <Textarea
              id={ids.yes}
              value={question.positive_criteria || ''}
              onChange={(e) => onUpdate({ ...question, positive_criteria: e.target.value })}
              className={compactTextarea}
              rows={2}
              placeholder="What makes this true?"
            />
          </div>
          <div>
            <FieldLabel hint="What makes a no answer correct." htmlFor={ids.no}>No when</FieldLabel>
            <Textarea
              id={ids.no}
              value={question.negative_criteria || ''}
              onChange={(e) => onUpdate({ ...question, negative_criteria: e.target.value })}
              className={compactTextarea}
              rows={2}
              placeholder="What makes this false?"
            />
          </div>
        </div>
      )}

      {(question.kind === 'select' || question.kind === 'score') && (
        <div className="space-y-1.5">
          <div className="flex items-center justify-between">
            <FieldLabel className="mb-0">
              {question.kind === 'score' ? 'Scale levels' : 'Options'} · {question.options.length}
            </FieldLabel>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="gap-1"
              onClick={() =>
                onUpdate({
                  ...question,
                  options: [
                    ...question.options,
                    { id: `option${question.options.length + 1}`, description: '' },
                  ],
                })
              }
            >
              <Plus className="h-3.5 w-3.5" />
              Add
            </Button>
          </div>

          {question.options.map((option, optIndex) => (
            <div key={optIndex} className="grid grid-cols-[minmax(0,9rem)_minmax(0,1fr)_28px] items-center gap-2">
              <Input
                size="sm"
                placeholder="Option ID"
                aria-label={`Option ${optIndex + 1} ID`}
                className="font-mono"
                value={option.id}
                onChange={(e) => {
                  const updated = [...question.options];
                  updated[optIndex] = { ...option, id: e.target.value };
                  onUpdate({ ...question, options: updated });
                }}
              />
              <Input
                size="sm"
                placeholder="Description"
                aria-label={`Option ${optIndex + 1} description`}
                value={option.description}
                onChange={(e) => {
                  const updated = [...question.options];
                  updated[optIndex] = { ...option, description: e.target.value };
                  onUpdate({ ...question, options: updated });
                }}
              />
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                aria-label={`Remove option ${optIndex + 1}`}
                title="Remove option"
                className="text-steel hover:text-destructive"
                onClick={() =>
                  onUpdate({ ...question, options: question.options.filter((_, i) => i !== optIndex) })
                }
                disabled={question.options.length <= 1}
              >
                <Trash2 className="h-3.5 w-3.5" />
              </Button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
