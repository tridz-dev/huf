import { FieldHint } from '../FieldHint';
import { Input } from '../../ui/input';
import { LOOP_HELP, LOOP_MODE_HELP } from '@/lib/flow/flowHelp';
import { Label } from '../../ui/label';
import { MoreOptions } from '../frame/MoreOptions';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '../../ui/select';
import { type ActionFormProps, BranchRows, Section, str } from './formKit';
import { ValueField } from './fields';
import { PARALLEL_MAX_CONCURRENCY } from '@/lib/flow-steps/parallelConfig';
import { useParallelEnabled } from '@/lib/flow-graph/useParallelEnabled';

export function LoopForm({ nodeId, cfg, patch, f, Err, title }: ActionFormProps) {
  const parallelOn = useParallelEnabled();
  const mode = cfg.mode === 'parallel' ? 'parallel' : 'sequential';
  // Offered while the server switch is on; a loop that is already parallel keeps showing the choice.
  const showMode = parallelOn || mode === 'parallel';
  return (
    <Section title={title} hint={LOOP_HELP}>
      <ValueField
        field="items"
        f={f}
        Err={Err}
        nodeId={nodeId}
        label="List to go through"
        hintTestId="flow-hint-loop-items"
        accept="list"
        placeholder="Choose a list with + Use data"
        hint="A list from the trigger or an earlier step, like the items of an order. The steps on the 'For each item' path run once for every entry."
        value={cfg.items}
        onChange={(v) => patch({ items: v === '' ? undefined : v })}
      />
      <ValueField
        field="collect"
        f={f}
        Err={Err}
        nodeId={nodeId}
        label="Result to collect"
        hintTestId="flow-hint-loop-collect"
        accept="one"
        scope="loop-body"
        placeholder="Choose a step inside the loop"
        hint="After each item, this is added to a list. When the loop is done, the next step gets that whole list. Pick the result of a step inside the loop, or the current item."
        value={cfg.collect}
        onChange={(v) => patch({ collect: v === '' ? undefined : v })}
      />
      {showMode && (
        <div data-testid="flow-loop-mode-group">
          <Label size="sm" id="loop-mode-label">How the items run</Label>
          <div role="radiogroup" aria-labelledby="loop-mode-label" className="mt-1 flex gap-2">
            {([['sequential', 'One after the other'], ['parallel', 'At the same time']] as const).map(([value, text]) => (
              <button
                key={value}
                type="button"
                role="radio"
                aria-checked={mode === value}
                data-testid={`flow-loop-mode-${value}`}
                disabled={value === 'parallel' && !parallelOn && mode !== 'parallel'}
                onClick={() => patch(value === 'parallel' ? { mode: 'parallel' } : { mode: undefined, max_concurrency: undefined })}
                className={`rounded-md border px-3 py-1.5 text-sm ${mode === value ? 'border-primary bg-primary/10 font-medium' : 'border-input'}`}
              >
                {text}
              </button>
            ))}
          </div>
          <FieldHint testId="flow-hint-loop-mode">{LOOP_MODE_HELP}</FieldHint>
          <Err field="mode" />
        </div>
      )}
      {mode === 'parallel' && (
        <div>
          <Label htmlFor="loop-concurrency" size="sm">Items at once</Label>
          <Input
            id="loop-concurrency"
            data-testid={f('max_concurrency')}
            type="number"
            min={1}
            max={PARALLEL_MAX_CONCURRENCY}
            value={typeof cfg.max_concurrency === 'number' ? cfg.max_concurrency : ''}
            placeholder="4"
            onChange={(e) => patch({ max_concurrency: e.target.value === '' ? undefined : parseInt(e.target.value, 10) })}
          />
          <FieldHint testId="flow-hint-loop-concurrency">{`The most items worked on together, up to ${PARALLEL_MAX_CONCURRENCY}. Leave empty for 4.`}</FieldHint>
          <Err field="max_concurrency" />
        </div>
      )}
      <MoreOptions defaultOpen={typeof cfg.max_iterations !== 'number' || !str(cfg.on_item_error)} testId="flow-more-options-loop">
        <div>
          <Label htmlFor="loop-max" size="sm">Most items to go through</Label>
          <Input
            id="loop-max"
            data-testid={f('max_iterations')}
            type="number"
            min={0}
            value={typeof cfg.max_iterations === 'number' ? cfg.max_iterations : ''}
            placeholder="10"
            onChange={(e) => patch({ max_iterations: e.target.value === '' ? undefined : parseInt(e.target.value, 10) })}
          />
          <FieldHint testId="flow-hint-loop-max">A safety limit. If the list is longer than this, the loop stops with a message instead of running.</FieldHint>
          <Err field="max_iterations" />
        </div>
        <div>
          <Label htmlFor="loop-on-error" size="sm">If one item fails</Label>
          <Select value={str(cfg.on_item_error)} onValueChange={(v) => patch({ on_item_error: v })}>
            <SelectTrigger id="loop-on-error" data-testid={f('on_item_error')}>
              <SelectValue placeholder="Choose..." />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="fail" description="The whole flow stops at the first item that fails." data-testid="flow-option-loop-on-error-fail">Stop the whole flow</SelectItem>
              <SelectItem value="skip" description="That item is left out and the rest carry on." data-testid="flow-option-loop-on-error-skip">Skip it and keep going</SelectItem>
            </SelectContent>
          </Select>
          <FieldHint testId="flow-hint-loop-on-error">Choose what happens when the steps inside the loop fail for one item.</FieldHint>
          <Err field="on_item_error" />
        </div>
      </MoreOptions>
      <BranchRows nodeId={nodeId} cfgType="foreach" cfg={cfg} />
      <Err field="branch.body" />
    </Section>
  );
}
