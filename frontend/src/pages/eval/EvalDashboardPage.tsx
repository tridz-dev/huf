import { useCallback, useEffect, useMemo, useState } from 'react';
import { Textarea } from '@/components/ui/textarea';
import { NativeSelect } from '@/components/ui/select';
import { Checkbox } from '@/components/ui/checkbox';
import { Link } from 'react-router-dom';
import { PageFrame } from '@/layouts/PageFrame';
import { Button } from '@/components/ui/button';
import { Tabs, TabsList, TabsTrigger, TabsContent } from '@/components/ui/tabs';
import {
  compareResults,
  getEvalCases,
  getEvalDatasets,
  getEvalResults,
  getEvalRuns,
  importEvalDataset,
  type CompareRow,
  type EvalCase,
  type EvalDataset,
  type EvalResult,
  type EvalRun,
  type ImportReport,
} from '@/services/eval/evalApi';

const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e));
const pct = (n?: number) => `${(n ?? 0).toFixed(1)}%`;

function ErrorLine({ msg }: { msg: string | null }) {
  return msg ? (
    <p role="alert" className="text-sm text-red-600">
      {msg}
    </p>
  ) : null;
}

function DatasetsTab({ onViewRuns }: { onViewRuns: (dataset: string) => void }) {
  const [datasets, setDatasets] = useState<EvalDataset[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [cases, setCases] = useState<EvalCase[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [content, setContent] = useState('');
  const [fmt, setFmt] = useState<'json' | 'csv'>('json');
  const [report, setReport] = useState<ImportReport | null>(null);
  const [importErr, setImportErr] = useState<string | null>(null);

  useEffect(() => {
    getEvalDatasets()
      .then(setDatasets)
      .catch((e) => setError(errMsg(e)))
      .finally(() => setLoading(false));
  }, []);

  const open = useCallback((name: string) => {
    setSelected(name);
    setReport(null);
    setImportErr(null);
    setCases([]);
    getEvalCases(name).then(setCases).catch((e) => setError(errMsg(e)));
  }, []);

  const runImport = async (dryRun: boolean) => {
    if (!selected) return;
    setImportErr(null);
    try {
      const r = await importEvalDataset({ dataset: selected, fmt, content, dryRun });
      setReport(r);
      if (!dryRun) setCases(await getEvalCases(selected));
    } catch (e) {
      setImportErr(errMsg(e));
    }
  };

  if (loading) return <p>Loading datasets...</p>;
  return (
    <div className="space-y-4">
      <ErrorLine msg={error} />
      {datasets.length === 0 && !error && <p>No evaluation datasets yet.</p>}
      <ul className="grid gap-2 sm:grid-cols-2">
        {datasets.map((d) => (
          <li key={d.name} className="rounded-md border p-3">
            <button type="button" className="font-medium text-left" onClick={() => open(d.name)}>
              {d.dataset_name || d.name}
            </button>
            <div className="text-xs text-steel">
              {d.case_count ?? 0} cases{d.target_agent ? ` · ${d.target_agent}` : ''}
            </div>
            <Button variant="ghost" size="sm" onClick={() => onViewRuns(d.name)}>
              View runs
            </Button>
          </li>
        ))}
      </ul>
      {selected && (
        <section aria-label="Dataset detail" className="space-y-3">
          <h2 className="font-medium">Cases in {selected}</h2>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left">
                  <th>Case</th>
                  <th>Input</th>
                  <th>Expected</th>
                </tr>
              </thead>
              <tbody>
                {cases.map((c) => (
                  <tr key={c.name}>
                    <td>{c.case_id || c.name}</td>
                    <td className="max-w-xs truncate">{c.input_prompt}</td>
                    <td className="max-w-xs truncate">{c.expected_output}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="space-y-2">
            <h3 className="font-medium">Import cases</h3>
            <NativeSelect aria-label="Format" value={fmt} onChange={(e) => setFmt(e.target.value as 'json' | 'csv')}>
              <option value="json">JSON</option>
              <option value="csv">CSV</option>
            </NativeSelect>
            <Textarea
              aria-label="Import content"
              className="font-mono text-xs"
              rows={6}
              value={content}
              onChange={(e) => setContent(e.target.value)}
            />
            <div className="flex gap-2">
              <Button variant="outline" disabled={!content.trim()} onClick={() => runImport(true)}>
                Validate
              </Button>
              <Button disabled={!content.trim()} onClick={() => runImport(false)}>
                Import
              </Button>
            </div>
            <ErrorLine msg={importErr} />
            {report && (
              <pre aria-label="Import report" className="overflow-x-auto rounded-md bg-muted p-2 text-xs">
                {JSON.stringify(report, null, 2)}
              </pre>
            )}
          </div>
        </section>
      )}
    </div>
  );
}

function ResultTable({ results }: { results: EvalResult[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="text-left">
            <th>Case</th>
            <th>Status</th>
            <th>Actual output</th>
            <th>Tool calls</th>
            <th>Failure reasons</th>
            <th>Run</th>
          </tr>
        </thead>
        <tbody>
          {results.map((r) => (
            <tr key={r.name}>
              <td>{r.case}</td>
              <td>{r.status}</td>
              <td className="max-w-xs truncate">{r.actual_output}</td>
              <td className="max-w-xs truncate font-mono text-xs">{r.actual_tool_calls_json}</td>
              <td className="max-w-xs truncate font-mono text-xs">{r.failure_reasons_json}</td>
              <td>{r.agent_run && <Link to={`/executions/${encodeURIComponent(r.agent_run)}`}>Agent run</Link>}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function RunsTab({ dataset, compareIds, onToggleCompare }: {
  dataset?: string;
  compareIds: string[];
  onToggleCompare: (id: string) => void;
}) {
  const [runs, setRuns] = useState<EvalRun[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [results, setResults] = useState<EvalResult[]>([]);

  useEffect(() => {
    getEvalRuns(dataset).then(setRuns).catch((e) => setError(errMsg(e)));
  }, [dataset]);

  const open = (name: string) => {
    setSelected(name);
    setResults([]);
    getEvalResults(name).then(setResults).catch((e) => setError(errMsg(e)));
  };

  return (
    <div className="space-y-4">
      {dataset && <p className="text-sm">Filtered by dataset {dataset}</p>}
      <ErrorLine msg={error} />
      {runs.length === 0 && !error && <p>No evaluation runs.</p>}
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left">
              <th>Compare</th>
              <th>Run</th>
              <th>Agent</th>
              <th>Status</th>
              <th>Pass rate</th>
              <th>Cost</th>
            </tr>
          </thead>
          <tbody>
            {runs.map((r) => (
              <tr key={r.name}>
                <td>
                  <Checkbox
                    aria-label={`Compare ${r.name}`}
                    checked={compareIds.includes(r.name)}
                    onCheckedChange={() => onToggleCompare(r.name)}
                  />
                </td>
                <td>
                  <button type="button" onClick={() => open(r.name)}>
                    {r.name}
                  </button>
                </td>
                <td>{r.agent}</td>
                <td>{r.status}</td>
                <td>{pct(r.pass_rate)}</td>
                <td>{(r.total_cost ?? 0).toFixed(4)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {selected && (
        <section aria-label="Run results" className="space-y-2">
          <h2 className="font-medium">Results for {selected}</h2>
          <ResultTable results={results} />
        </section>
      )}
    </div>
  );
}

function CompareTab({ ids }: { ids: string[] }) {
  const [rows, setRows] = useState<CompareRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [a, b] = ids;

  useEffect(() => {
    setRows(null);
    setError(null);
    if (!a || !b) return;
    Promise.all([getEvalResults(a), getEvalResults(b)])
      .then(([ra, rb]) => setRows(compareResults(ra, rb)))
      .catch((e) => setError(errMsg(e)));
  }, [a, b]);

  const regressions = useMemo(() => (rows ?? []).filter((r) => r.kind === 'regression').length, [rows]);

  if (ids.length !== 2) return <p>Select exactly two runs on the Runs tab to compare.</p>;
  return (
    <div className="space-y-3">
      <ErrorLine msg={error} />
      <p className="text-sm">
        {a} (baseline) vs {b}: {regressions} regression{regressions === 1 ? '' : 's'}
      </p>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left">
              <th>Case</th>
              <th>{a}</th>
              <th>{b}</th>
              <th>Change</th>
            </tr>
          </thead>
          <tbody>
            {(rows ?? []).map((r) => (
              <tr key={r.case} data-kind={r.kind} className={r.kind === 'regression' ? 'bg-red-50 text-red-700' : ''}>
                <td>{r.case}</td>
                <td>{r.a?.status ?? '-'}</td>
                <td>{r.b?.status ?? '-'}</td>
                <td>{r.kind}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export function EvalDashboardPage() {
  const [tab, setTab] = useState('datasets');
  const [runDataset, setRunDataset] = useState<string | undefined>();
  const [compareIds, setCompareIds] = useState<string[]>([]);

  const toggle = (id: string) =>
    setCompareIds((cur) => (cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id].slice(-2)));

  return (
    <PageFrame title="Evaluations">
      <Tabs value={tab} onValueChange={setTab}>
        <TabsList>
          <TabsTrigger value="datasets">Datasets</TabsTrigger>
          <TabsTrigger value="runs">Runs</TabsTrigger>
          <TabsTrigger value="compare">Compare</TabsTrigger>
        </TabsList>
        <TabsContent value="datasets">
          <DatasetsTab
            onViewRuns={(d) => {
              setRunDataset(d);
              setTab('runs');
            }}
          />
        </TabsContent>
        <TabsContent value="runs">
          <RunsTab dataset={runDataset} compareIds={compareIds} onToggleCompare={toggle} />
        </TabsContent>
        <TabsContent value="compare">
          <CompareTab ids={compareIds} />
        </TabsContent>
      </Tabs>
    </PageFrame>
  );
}

export default EvalDashboardPage;
