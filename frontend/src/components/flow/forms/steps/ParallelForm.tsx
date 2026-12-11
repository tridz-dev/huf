import { Input } from '../../../ui/input';
import { Label } from '../../../ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '../../../ui/select';
import { FieldHint } from '../../FieldHint';
import { type ActionFormProps, Section, str } from '../formKit';
import { useFlowContext } from '../../../../contexts/FlowContext';
import { edgeRoute } from '../../../../services/flowSerializer';
import { PARALLEL_HELP } from '@/lib/flow/flowHelp';
import { PARALLEL_MAX_CONCURRENCY, parallelProblems } from '@/lib/flow-steps/parallelConfig';

/** Parses a number box; an empty box is undefined so the saved setting is simply left out. */
const toNumber = (raw: string): number | undefined => (raw.trim() === '' ? undefined : Number(raw));

/**
 * The Run in parallel step (graph-IR `parallel`): every path leaving this step runs at once and the step
 * waits for them according to "When done". The paths themselves are drawn on the canvas.
 */
export function ParallelForm({ nodeId, cfg, patch, f, Err }: ActionFormProps) {
  const { activeFlow } = useFlowContext();
  const branchCount = (activeFlow?.edges ?? []).filter((e) => e.source === nodeId && edgeRoute(e) === 'body').length;
  const problems = parallelProblems(cfg, branchCount);
  const problem = (field: string) => problems.find((p) => p.field === field)?.message;
  const join = str(cfg.join) || 'all';
  const onError = str(cfg.on_branch_error) || 'fail';

  return (
    <Section title="Run in parallel" hint={PARALLEL_HELP}>
      <div className="space-y-1" data-testid="flow-parallel-branches-count">
        <Label size="sm">Paths that run at once</Label>
        <p className="text-xs text-muted-foreground" data-testid="flow-parallel-count">
          {branchCount === 1 ? '1 path' : `${branchCount} paths`}
        </p>
        {problem('branches') ? <p className="text-xs text-destructive" data-testid="flow-parallel-error-branches">{problem('branches')}</p> : null}
      </div>

      <div>
        <Label htmlFor={`parallel-join-${nodeId}`} size="sm">When done</Label>
        <Select value={join} onValueChange={(v) => patch({ join: v, first_n: v === 'first_n' ? cfg.first_n : undefined })}>
          <SelectTrigger id={`parallel-join-${nodeId}`} data-testid={f('join')}>
            <SelectValue placeholder="Choose..." />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all" description="Wait until every path is finished." data-testid="flow-option-parallel-join-all">All paths are done</SelectItem>
            <SelectItem value="any" description="Go on as soon as one path is finished." data-testid="flow-option-parallel-join-any">The first path is done</SelectItem>
            <SelectItem value="first_n" description="Go on once a set number of paths are finished." data-testid="flow-option-parallel-join-first-n">A set number of paths are done</SelectItem>
          </SelectContent>
        </Select>
        <FieldHint testId="flow-hint-parallel-join">Paths that are still running when the step is done are stopped.</FieldHint>
        <Err field="join" />
      </div>

      {join === 'first_n' ? (
        <div>
          <Label htmlFor={`parallel-first-n-${nodeId}`} size="sm">Paths to wait for</Label>
          <Input
            id={`parallel-first-n-${nodeId}`}
            data-testid={f('first_n')}
            type="number"
            min={1}
            max={Math.max(1, branchCount)}
            value={typeof cfg.first_n === 'number' ? cfg.first_n : ''}
            placeholder="1"
            aria-invalid={problem('first_n') ? true : undefined}
            onChange={(e) => patch({ first_n: toNumber(e.target.value) })}
          />
          <FieldHint testId="flow-hint-parallel-first-n">How many paths must be finished before the step moves on.</FieldHint>
          {problem('first_n') ? <p className="text-xs text-destructive" data-testid="flow-parallel-error-first_n">{problem('first_n')}</p> : null}
        </div>
      ) : null}

      <div>
        <Label htmlFor={`parallel-on-error-${nodeId}`} size="sm">If one path fails</Label>
        <Select value={onError} onValueChange={(v) => patch({ on_branch_error: v })}>
          <SelectTrigger id={`parallel-on-error-${nodeId}`} data-testid={f('on_branch_error')}>
            <SelectValue placeholder="Choose..." />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="fail" description="The step fails as soon as one path fails." data-testid="flow-option-parallel-error-fail">Stop the whole step</SelectItem>
            <SelectItem value="continue" description="The failed path is left out and the others carry on." data-testid="flow-option-parallel-error-continue">Keep the other paths going</SelectItem>
          </SelectContent>
        </Select>
        <FieldHint testId="flow-hint-parallel-on-error">Choose what happens when one of the paths fails.</FieldHint>
        <Err field="on_branch_error" />
      </div>

      <div>
        <Label htmlFor={`parallel-max-${nodeId}`} size="sm">Most paths at once (reserved, no effect today)</Label>
        <Input
          id={`parallel-max-${nodeId}`}
          data-testid={f('max_concurrency')}
          type="number"
          min={1}
          max={PARALLEL_MAX_CONCURRENCY}
          value={typeof cfg.max_concurrency === 'number' ? cfg.max_concurrency : ''}
          placeholder="4"
          aria-invalid={problem('max_concurrency') ? true : undefined}
          onChange={(e) => patch({ max_concurrency: toNumber(e.target.value) })}
        />
        <FieldHint testId="flow-hint-parallel-max">Reserved: paths currently run one after another, in order, so this has no effect and gives no speed-up.</FieldHint>
        {problem('max_concurrency') ? <p className="text-xs text-destructive" data-testid="flow-parallel-error-max_concurrency">{problem('max_concurrency')}</p> : null}
      </div>
    </Section>
  );
}
