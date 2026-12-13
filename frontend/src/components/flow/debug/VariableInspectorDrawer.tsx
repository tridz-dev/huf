import { useCallback, useEffect, useState } from 'react';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '../../ui/sheet';
import { Button } from '../../ui/button';
import {
  continueFromBreakpoint,
  forkRunWithOverrides,
  getBreakpoints,
  getDebugSnapshot,
  getDebugSteps,
  rewindRun,
  setBreakpoint,
  type DebugSnapshot,
  type DebugStep,
} from '@/services/trace/flowDebugApi';

interface VariableInspectorDrawerProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  flowId: string | null;
  /** The test run to inspect. Nothing is loaded without one. */
  flowRunId: string | null;
}

const messageOf = (e: unknown) => (e instanceof Error ? e.message : 'Something went wrong.');

/** Shows the variables a test run had before each step, with breakpoints, continue and rewind. */
export function VariableInspectorDrawer({ open, onOpenChange, flowId, flowRunId }: VariableInspectorDrawerProps) {
  const [steps, setSteps] = useState<DebugStep[]>([]);
  const [breakpoints, setBreakpoints] = useState<string[]>([]);
  const [selected, setSelected] = useState<DebugStep | null>(null);
  const [snapshot, setSnapshot] = useState<DebugSnapshot | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [overridesText, setOverridesText] = useState('');
  const [forkedId, setForkedId] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    if (!flowRunId) return;
    setError(null);
    try {
      setSteps(await getDebugSteps(flowRunId));
      if (flowId) setBreakpoints(await getBreakpoints(flowId));
    } catch (e) {
      setError(messageOf(e));
    }
  }, [flowId, flowRunId]);

  useEffect(() => {
    if (!open || !flowRunId) {
      setSteps([]);
      setSelected(null);
      setSnapshot(null);
      setError(null);
      return;
    }
    void refresh();
  }, [open, flowRunId, refresh]);

  const pick = async (step: DebugStep) => {
    if (!flowRunId) return;
    setSelected(step);
    setSnapshot(null);
    setError(null);
    try {
      setSnapshot(await getDebugSnapshot(flowRunId, step.node_id, step.seq));
    } catch (e) {
      setError(messageOf(e));
    }
  };

  const act = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
      await refresh();
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  };

  const fork = () => {
    if (!flowRunId || !selected) return;
    let parsed: object = {};
    if (overridesText.trim()) {
      try {
        parsed = JSON.parse(overridesText);
      } catch {
        setError('Changes must be valid JSON, like {"vars": {"name": "x"}}.');
        return;
      }
    }
    void act(async () => setForkedId((await forkRunWithOverrides(flowRunId, selected.node_id, parsed, selected.seq)).flow_run_id));
  };

  const toggle = (nodeId: string) => {
    if (!flowId) return;
    const on = breakpoints.includes(nodeId);
    void act(async () => setBreakpoints(await setBreakpoint(flowId, nodeId, !on)));
  };

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-xl" data-testid="variable-inspector">
        <SheetHeader>
          <SheetTitle>Variables</SheetTitle>
          <SheetDescription>What this test run knew before each step. Secrets and personal data are hidden.</SheetDescription>
        </SheetHeader>
        <div className="mt-4 grid gap-3">
          {!flowRunId && <p className="text-sm text-muted-foreground" data-testid="inspector-empty">Run a test to inspect its variables.</p>}
          {error && <p role="alert" className="text-sm text-destructive" data-testid="inspector-error">{error}</p>}
          {flowRunId && steps.length === 0 && !error && <p className="text-sm text-muted-foreground" data-testid="inspector-no-steps">No snapshots yet, or they expired.</p>}
          <ul className="grid gap-1" data-testid="inspector-steps">
            {steps.map((step) => (
              <li key={step.seq} className="flex items-center gap-2">
                <button
                  type="button"
                  className={`flex-1 rounded border px-2 py-1 text-left text-sm ${selected?.seq === step.seq ? 'border-primary' : 'border-line'}`}
                  onClick={() => void pick(step)}
                  data-testid={`inspector-step-${step.seq}`}
                >
                  {step.node_id}
                </button>
                <Button
                  type="button"
                  size="sm"
                  variant={breakpoints.includes(step.node_id) ? 'default' : 'outline'}
                  aria-pressed={breakpoints.includes(step.node_id)}
                  disabled={busy}
                  onClick={() => toggle(step.node_id)}
                  data-testid={`inspector-breakpoint-${step.seq}`}
                >
                  Breakpoint
                </Button>
              </li>
            ))}
          </ul>
          {selected && (
            <div className="grid gap-2" data-testid="inspector-detail">
              {snapshot?.note && <p className="text-meta text-muted-foreground">{snapshot.note}</p>}
              {snapshot?.cut && <p className="text-meta text-muted-foreground" data-testid="inspector-cut">Some values were shortened.</p>}
              <pre className="max-h-96 overflow-auto rounded border border-line bg-muted/40 p-2 text-xs" data-testid="inspector-variables">
                {snapshot ? JSON.stringify(snapshot.variables, null, 2) : 'Loading...'}
              </pre>
              <textarea
                className="min-h-20 rounded border border-line p-2 font-mono text-xs"
                placeholder='Changes as JSON, e.g. {"vars": {"name": "x"}, "steps": {"step_id": {"output": 1}}}'
                value={overridesText}
                onChange={(e) => setOverridesText(e.target.value)}
                data-testid="inspector-overrides"
              />
              <Button type="button" size="sm" variant="outline" disabled={busy || !flowRunId} onClick={fork} data-testid="inspector-fork">
                Run again from here with these changes
              </Button>
              {forkedId && <p className="text-meta text-muted-foreground" data-testid="inspector-forked">Started a new test run: {forkedId}</p>}
              <div className="flex gap-2">
                <Button type="button" size="sm" disabled={busy || !flowRunId} onClick={() => flowRunId && void act(() => continueFromBreakpoint(flowRunId))} data-testid="inspector-continue">
                  Continue
                </Button>
                <Button type="button" size="sm" variant="outline" disabled={busy || !flowRunId} onClick={() => flowRunId && void act(() => rewindRun(flowRunId, selected.node_id))} data-testid="inspector-rewind">
                  Rewind to here
                </Button>
              </div>
            </div>
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}
