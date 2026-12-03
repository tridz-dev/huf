/** Health strip with the Not working list, and the ingestion queue with Retry failed. */
import { Link } from 'react-router-dom';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import type { OverviewData } from '@/services/knowledge/insightsApi';
import { Panel, Stat } from './Panels';

const n = (v: number) => v.toLocaleString();

export function HealthPanel({ health }: { health: OverviewData['health'] }) {
  const shown = health.problems.slice(0, 3);
  const more = health.problems.length - shown.length;
  return (
    <Panel title="Knowledge health">
      <div className="mb-3 grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Stat value={n(health.sources)} label="sources" />
        <Stat value={n(health.working)} label="working" tone="good" />
        <Stat value={n(health.not_working)} label="not working" tone={health.not_working ? 'bad' : undefined} />
        <Stat value={n(health.indexing)} label="indexing" tone="signal" />
      </div>
      {health.problems.length === 0 ? (
        <p className="text-ui-text text-steel">Every source is working.</p>
      ) : (
        <>
          <p className="mb-2 text-ui-text text-warning" role="status">
            <b className="font-semibold">{n(health.problems.length)} {health.problems.length === 1 ? 'source needs' : 'sources need'} attention.</b> Fix them to restore search.
          </p>
          <ul className="divide-y divide-line border-t border-line" data-testid="problem-list">
            {shown.map((p) => (
              <li key={p.source} className="flex items-center gap-3 py-2.5">
                <div className="min-w-0 flex-1">
                  <b className="block truncate text-ui-text font-semibold text-ink">{p.label}</b>
                  <span className="block text-micro text-steel">{p.reason}</span>
                </div>
                <Badge variant="pill-warning">{p.pill}</Badge>
                <Button asChild size="sm">
                  <Link to={`/knowledge/${encodeURIComponent(p.source)}`}>Fix</Link>
                </Button>
              </li>
            ))}
          </ul>
          {more > 0 && <p className="pt-2 text-micro text-steel">+ {more} more not working</p>}
        </>
      )}
    </Panel>
  );
}

const QUEUE_ROWS = 8;

export function IngestionPanel({ ingestion, onRetry, retrying }: { ingestion: OverviewData['ingestion']; onRetry: (inputs?: string[]) => void; retrying: boolean }) {
  const { counts, rows } = ingestion;
  return (
    <Panel title="Ingestion queue" aside={`${n(counts.running)} running · ${n(counts.failed)} failed`}>
      {rows.length === 0 ? (
        <p className="text-ui-text text-steel">Nothing is waiting or failing.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-micro">
            <thead>
              <tr className="text-left text-meta uppercase text-steel">
                <th className="py-1.5 pr-2 font-normal">Document</th>
                <th className="py-1.5 pr-2 font-normal">Source</th>
                <th className="py-1.5 pr-2 font-normal">Status</th>
                <th className="w-0 p-0"><span className="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {rows.slice(0, QUEUE_ROWS).map((r) => (
                <tr key={r.name} className="border-t border-line">
                  <td className="max-w-[10rem] truncate py-1.5 pr-2 text-ink">{r.document}</td>
                  <td className="max-w-[8rem] truncate py-1.5 pr-2 text-steel">{r.source}</td>
                  <td className="py-1.5 pr-2">
                    {r.status === 'Error' ? (
                      <Badge variant="pill-danger" title={r.error ?? undefined}>Failed</Badge>
                    ) : (
                      <Badge variant="pill-info">{r.status === 'Processing' ? 'Processing' : 'Queued'}</Badge>
                    )}
                    {r.status === 'Error' && r.error && <span className="mt-0.5 block max-w-[14rem] truncate text-meta text-steel">{r.error}</span>}
                  </td>
                  <td className="py-1.5 text-right">
                    {r.status === 'Error' && (
                      <Button size="sm" variant="outline" disabled={retrying} onClick={() => onRetry([r.name])}>Retry</Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {rows.length > QUEUE_ROWS && <p className="pt-2 text-micro text-steel">+ {n(rows.length - QUEUE_ROWS)} more in the queue</p>}
      {counts.failed > 0 && (
        <div className="flex justify-end pt-3">
          <Button size="sm" disabled={retrying} onClick={() => onRetry()}>Retry failed ({n(counts.failed)})</Button>
        </div>
      )}
    </Panel>
  );
}
