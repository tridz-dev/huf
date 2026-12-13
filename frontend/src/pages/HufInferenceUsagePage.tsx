import { useEffect, useState } from 'react';
import { BalanceWidget } from '@/components/hufInference/BalanceWidget';
import { getHufUsage, microsToUsd, type UsageGroupBy, type UsageRow } from '@/services/hufInferenceAccountApi';

const GROUPS: { id: UsageGroupBy; label: string }[] = [
  { id: 'model', label: 'Model' },
  { id: 'agent', label: 'Agent' },
  { id: 'run', label: 'Run' },
  { id: 'day', label: 'Day' },
];

export default function HufInferenceUsagePage() {
  const [groupBy, setGroupBy] = useState<UsageGroupBy>('model');
  const [rows, setRows] = useState<UsageRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    setRows(null);
    setError(null);
    getHufUsage({ groupBy })
      .then((r) => live && setRows(r))
      .catch(() => live && setError('Could not load usage.'));
    return () => {
      live = false;
    };
  }, [groupBy]);

  return (
    <div className="flex flex-col gap-6 p-6">
      <div className="flex items-start justify-between gap-4">
        <h1 className="text-xl font-semibold">Usage</h1>
        <BalanceWidget />
      </div>
      <div role="tablist" className="flex gap-2">
        {GROUPS.map((g) => (
          <button
            key={g.id}
            role="tab"
            aria-selected={g.id === groupBy}
            onClick={() => setGroupBy(g.id)}
            className={`rounded-md border px-3 py-1 text-sm ${g.id === groupBy ? 'bg-muted font-medium' : ''}`}
          >
            {g.label}
          </button>
        ))}
      </div>
      {error && <p className="text-sm text-destructive">{error}</p>}
      {rows && rows.length === 0 && <p className="text-sm text-muted-foreground">No usage yet</p>}
      {rows && rows.length > 0 && (
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-muted-foreground">
              <th>{GROUPS.find((g) => g.id === groupBy)?.label}</th>
              <th>Requests</th>
              <th>Input tokens</th>
              <th>Output tokens</th>
              <th>Errors</th>
              <th>Cost</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.key}>
                <td>{r.key}</td>
                <td>{r.requests}</td>
                <td>{r.input_tokens}</td>
                <td>{r.output_tokens}</td>
                <td>{r.errors}</td>
                <td>${microsToUsd(r.charge_usd_micros).toFixed(4)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
