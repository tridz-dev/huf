import { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { toast } from 'sonner';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { NativeSelect } from '@/components/ui/select';
import { Skeleton } from '@/components/ui/skeleton';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { Textarea } from '@/components/ui/textarea';
import { DecisionEmptyState } from '@/components/decision/DecisionEmptyState';
import { db } from '@/lib/frappe-sdk';
import { doctype } from '@/data/doctypes';
import { usePermissions } from '@/contexts/PermissionsContext';
import {
  deleteEvalSet,
  getEvalSet,
  getEvalTrend,
  listEvalRuns,
  saveEvalSet,
  type EvalCase,
  type EvalRunSummary,
  type EvalSet,
  type EvalTrendPoint,
} from '@/services/decision/decisionEvalApi';
import { CasesFromCallsDialog } from './CasesFromCallsDialog';
import { CsvImportDialog } from './CsvImportDialog';
import { EvalCaseDialog } from './EvalCaseDialog';
import { EvalTrend } from './EvalTrend';
import { StartRunDialog } from './StartRunDialog';
import { formatPercent, pillForRunStatus, safeParse, summarizeObject } from './evalFormat';

interface EvalSetEditorProps {
  /** Eval set name, or `new`. */
  setName: string;
}

/** Create a set (title and policy), then edit its cases, import, run and see past runs. */
export function EvalSetEditor({ setName }: EvalSetEditorProps) {
  return setName === 'new' ? <NewEvalSet /> : <ExistingEvalSet setName={setName} />;
}

function NewEvalSet() {
  const navigate = useNavigate();
  const [policies, setPolicies] = useState<string[]>([]);
  const [title, setTitle] = useState('');
  const [policy, setPolicy] = useState('');
  const [description, setDescription] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    db.getDocList(doctype['Decision Policy'], { fields: ['name'], orderBy: { field: 'modified', order: 'desc' }, limit: 500 })
      .then((rows) => setPolicies((rows as { name: string }[]).map((r) => r.name)))
      .catch(() => setPolicies([]));
  }, []);

  const create = async () => {
    setBusy(true);
    try {
      const { name } = await saveEvalSet({ title: title.trim(), policy, description, label_source: 'manual', cases: [] });
      toast.success('Evaluation set created');
      navigate(`/decision-evals/${name}`, { replace: true });
    } catch {
      // handleFrappeError already surfaced the message.
    } finally {
      setBusy(false);
    }
  };

  return (
    <form
      className="max-w-lg space-y-4"
      onSubmit={(e) => {
        e.preventDefault();
        void create();
      }}
    >
      <div className="space-y-1.5">
        <Label htmlFor="set-title">Title</Label>
        <Input id="set-title" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Support tickets, March" />
      </div>
      <div className="space-y-1.5">
        <Label htmlFor="set-policy">Policy</Label>
        <NativeSelect id="set-policy" value={policy} onChange={(e) => setPolicy(e.target.value)}>
          <option value="">Choose a policy</option>
          {policies.map((p) => (
            <option key={p} value={p}>
              {p}
            </option>
          ))}
        </NativeSelect>
      </div>
      <div className="space-y-1.5">
        <Label htmlFor="set-description">Description</Label>
        <Textarea id="set-description" rows={3} value={description} onChange={(e) => setDescription(e.target.value)} />
      </div>
      <Button type="submit" disabled={busy || !title.trim() || !policy}>
        {busy ? 'Creating' : 'Create set'}
      </Button>
    </form>
  );
}

function ExistingEvalSet({ setName }: { setName: string }) {
  const navigate = useNavigate();
  const { hasCapability } = usePermissions();
  const canAuthor = hasCapability('decision.author');
  const canRun = canAuthor && hasCapability('decision.run');

  const [doc, setDoc] = useState<EvalSet | null>(null);
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [cases, setCases] = useState<EvalCase[]>([]);
  const [dirty, setDirty] = useState(false);
  const [loading, setLoading] = useState(true);
  const [runs, setRuns] = useState<EvalRunSummary[]>([]);
  const [trend, setTrend] = useState<EvalTrendPoint[]>([]);
  const [editing, setEditing] = useState<{ index: number | null; value: EvalCase | null } | null>(null);
  const [csvOpen, setCsvOpen] = useState(false);
  const [callsOpen, setCallsOpen] = useState(false);
  const [runOpen, setRunOpen] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const next = await getEvalSet(setName);
      setDoc(next);
      setTitle(next.title);
      setDescription(next.description);
      setCases(next.cases);
      setDirty(false);
      const [runList, points] = await Promise.all([
        listEvalRuns({ eval_set: setName, limit: 20 }).catch(() => []),
        getEvalTrend(setName).catch(() => []),
      ]);
      setRuns(runList);
      setTrend(points);
    } catch {
      setDoc(null);
    } finally {
      setLoading(false);
    }
  }, [setName]);

  useEffect(() => {
    void load();
  }, [load]);

  if (loading) return <Skeleton className="h-64 w-full" data-testid="eval-set-loading" />;
  if (!doc) {
    return <DecisionEmptyState title="Evaluation set not found" description="It may have been deleted, or you may not have access." />;
  }

  const edit = (next: EvalCase[]) => {
    setCases(next);
    setDirty(true);
  };

  const save = async () => {
    setSaving(true);
    try {
      await saveEvalSet({ name: doc.name, title: title.trim(), policy: doc.policy, description, label_source: doc.label_source, cases });
      toast.success('Saved');
      await load();
    } catch {
      // handleFrappeError already surfaced the message.
    } finally {
      setSaving(false);
    }
  };

  const remove = async () => {
    try {
      await deleteEvalSet(doc.name);
      toast.success('Evaluation set deleted');
      navigate('/decision-evals');
    } catch {
      setConfirmDelete(false);
    }
  };

  return (
    <div className="space-y-8">
      <div className="grid gap-4 md:grid-cols-2">
        <div className="space-y-1.5">
          <Label htmlFor="set-title">Title</Label>
          <Input
            id="set-title"
            value={title}
            disabled={!canAuthor}
            onChange={(e) => {
              setTitle(e.target.value);
              setDirty(true);
            }}
          />
        </div>
        <div className="space-y-1.5">
          <Label>Policy</Label>
          <p className="flex h-control-md items-center text-ui-text">
            <Link to={`/decision-policies/${encodeURIComponent(doc.policy)}`} className="text-signal-ink underline-offset-4 hover:underline">
              {doc.policy}
            </Link>
          </p>
        </div>
        <div className="space-y-1.5 md:col-span-2">
          <Label htmlFor="set-description">Description</Label>
          <Textarea
            id="set-description"
            rows={2}
            value={description}
            disabled={!canAuthor}
            onChange={(e) => {
              setDescription(e.target.value);
              setDirty(true);
            }}
          />
        </div>
      </div>

      <section aria-labelledby="cases-heading" className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 id="cases-heading" className="text-body-text font-medium text-ink">
            Cases <span className="font-mono text-steel">{cases.length}</span>
          </h2>
          {canAuthor && (
            <div className="flex flex-wrap gap-2">
              <Button variant="outline" size="sm" onClick={() => setEditing({ index: null, value: null })}>
                Add case
              </Button>
              <Button variant="outline" size="sm" onClick={() => setCsvOpen(true)} disabled={dirty} title={dirty ? 'Save your changes before importing' : undefined}>
                Import CSV
              </Button>
              <Button variant="outline" size="sm" onClick={() => setCallsOpen(true)}>
                From recorded calls
              </Button>
            </div>
          )}
        </div>
        {dirty && <p className="text-meta text-steel">You have unsaved changes. Import is available after you save.</p>}
        {cases.length === 0 ? (
          <DecisionEmptyState
            title="No cases yet"
            description="Add cases by hand, import a CSV, or build them from recorded calls."
            action={canAuthor ? { label: 'Add case', onClick: () => setEditing({ index: null, value: null }) } : undefined}
          />
        ) : (
          <div className="overflow-x-auto rounded border border-line">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="w-10">#</TableHead>
                  <TableHead>State</TableHead>
                  <TableHead>Expected</TableHead>
                  <TableHead>Tags</TableHead>
                  <TableHead className="text-right">Weight</TableHead>
                  {canAuthor && <TableHead className="text-right">Actions</TableHead>}
                </TableRow>
              </TableHeader>
              <TableBody>
                {cases.map((c, index) => (
                  <TableRow key={index} data-testid={`case-row-${index}`}>
                    <TableCell className="font-mono">{index + 1}</TableCell>
                    <TableCell className="max-w-[18rem] truncate font-mono text-meta">{summarizeObject(safeParse(c.state_json, {}))}</TableCell>
                    <TableCell className="max-w-[14rem] truncate font-mono text-meta">{summarizeObject(safeParse(c.expected_json, {}))}</TableCell>
                    <TableCell>{c.tags}</TableCell>
                    <TableCell className="text-right font-mono">{c.weight ?? 1}</TableCell>
                    {canAuthor && (
                      <TableCell className="space-x-2 text-right">
                        <Button variant="link" size="sm" className="h-auto p-0" onClick={() => setEditing({ index, value: c })}>
                          Edit
                        </Button>
                        <Button variant="link" size="sm" className="h-auto p-0 text-destructive" onClick={() => edit(cases.filter((_, i) => i !== index))}>
                          Remove
                        </Button>
                      </TableCell>
                    )}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        )}
      </section>

      <div className="flex flex-wrap items-center gap-2">
        {canAuthor && (
          <Button onClick={() => void save()} disabled={!dirty || saving || !title.trim()}>
            {saving ? 'Saving' : 'Save changes'}
          </Button>
        )}
        <Button
          variant="outline"
          onClick={() => setRunOpen(true)}
          disabled={!canRun || dirty || cases.length === 0}
          title={!canRun ? 'You need the run and author capabilities to start an evaluation' : dirty ? 'Save your changes first' : undefined}
        >
          Run evaluation
        </Button>
        {canAuthor &&
          (confirmDelete ? (
            <span className="flex items-center gap-2 text-ui-text">
              Delete this set?
              <Button variant="destructive" size="sm" onClick={() => void remove()}>
                Delete
              </Button>
              <Button variant="outline" size="sm" onClick={() => setConfirmDelete(false)}>
                Keep
              </Button>
            </span>
          ) : (
            <Button variant="ghost" onClick={() => setConfirmDelete(true)}>
              Delete set
            </Button>
          ))}
      </div>

      {trend.length > 0 && (
        <section aria-labelledby="trend-heading" className="space-y-3">
          <h2 id="trend-heading" className="text-body-text font-medium text-ink">
            Accuracy over runs
          </h2>
          <EvalTrend points={trend} />
        </section>
      )}

      <section aria-labelledby="runs-heading" className="space-y-3">
        <h2 id="runs-heading" className="text-body-text font-medium text-ink">
          Runs
        </h2>
        {runs.length === 0 ? (
          <p className="text-ui-text text-steel">This set has not been run yet.</p>
        ) : (
          <ul className="divide-y divide-line rounded border border-line">
            {runs.map((run) => (
              <li key={run.name}>
                <Link to={`/decision-evals/runs/${run.name}`} className="flex flex-wrap items-center gap-3 px-3 py-2 hover:bg-paper-deep">
                  <span className="font-mono text-ui-text">{run.name}</span>
                  <Badge variant={pillForRunStatus(run.status)}>{run.status}</Badge>
                  <span className="text-meta text-steel">
                    v{run.policy_version ?? '–'} · {run.deployments.length} deployments
                  </span>
                  <span className="ml-auto font-mono text-meta text-steel">
                    {run.progress_done}/{run.progress_total}
                    {run.status === 'Done' && ` · ${formatPercent(run.progress_total ? run.progress_done / run.progress_total : null, 0)}`}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </section>

      <EvalCaseDialog
        open={editing !== null}
        onOpenChange={(open) => !open && setEditing(null)}
        initial={editing?.value ?? null}
        questions={doc.questions}
        onSave={(value) => {
          if (editing?.index === null || editing === null) edit([...cases, value]);
          else edit(cases.map((c, i) => (i === editing.index ? value : c)));
        }}
      />
      <CsvImportDialog open={csvOpen} onOpenChange={setCsvOpen} evalSet={doc.name} questions={doc.questions} policy={doc.policy} onImported={() => void load()} />
      <CasesFromCallsDialog open={callsOpen} onOpenChange={setCallsOpen} policy={doc.policy} onAdd={(added) => edit([...cases, ...added])} />
      <StartRunDialog open={runOpen} onOpenChange={setRunOpen} evalSet={doc.name} policy={doc.policy} caseCount={cases.length} />
    </div>
  );
}
