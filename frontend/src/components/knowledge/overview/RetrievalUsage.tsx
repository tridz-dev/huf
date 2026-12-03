/** Retrieval quality, usage and cost, citation hit-rate and top missed queries. */
import { Link } from 'react-router-dom';
import { Button } from '@/components/ui/button';
import type { OverviewData } from '@/services/knowledge/insightsApi';
import { deltaLabel, formatMoney, formatPct, NO_DATA, sparkPoints, sumDisplayedMoney } from './overviewFormat';
import { NotAvailable, Panel, Stat } from './Panels';

/** A trend line needs a few days of data; fewer points would draw stray dots. */
export const MIN_TREND_POINTS = 3;

const n = (v: number) => v.toLocaleString();

export function RetrievalPanel({ retrieval }: { retrieval: OverviewData['retrieval'] }) {
  if (!retrieval.available) return <Panel title="Retrieval quality"><NotAvailable reason={retrieval.reason} /></Panel>;
  const { current: c, prior: p, series } = retrieval;
  if (c.searches === 0) {
    return <Panel title="Retrieval quality"><p className="text-ui-text text-steel">No agent searches in this period yet.</p></Panel>;
  }
  const dSearch = deltaLabel(c.searches, p.searches, 'count');
  const dScore = deltaLabel(c.avg_top_score, p.avg_top_score, 'score');
  const dZero = deltaLabel(c.zero_result_rate, p.zero_result_rate, 'rate-bad');
  // Keyword (BM25) scores are open-ended: scale the line to the period's best day so it stays on the chart.
  const hasTrend = series.filter((d) => d.avg_top_score != null).length >= MIN_TREND_POINTS;
  const scoreMax = Math.max(1, ...series.map((d) => d.avg_top_score ?? 0));
  const scoreLine = sparkPoints(series.map((d) => (d.avg_top_score == null ? null : d.avg_top_score / scoreMax)), 400, 90);
  const zeroLine = sparkPoints(series.map((d) => d.zero_result_rate), 400, 90);
  return (
    <Panel title="Retrieval quality">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Stat value={n(c.searches)} label="searches" note={dSearch?.text} />
        <Stat value={c.avg_top_score == null ? NO_DATA : c.avg_top_score.toFixed(2)} label="average match score" note={dScore?.text} tone={dScore?.tone === 'bad' ? 'bad' : undefined} />
        <Stat value={formatPct(c.zero_result_rate)} label="no-answer rate" note={dZero?.text} tone={dZero?.tone === 'bad' ? 'bad' : undefined} />
        <Stat value={formatPct(c.low_score_rate)} label="weak matches" note={c.p95_latency_ms != null ? `Most searches finish within ${n(c.p95_latency_ms)} ms` : null} />
      </div>
      {hasTrend && (<>
      <svg viewBox="-8 -8 416 106" preserveAspectRatio="none" className="mt-4 h-32 w-full" role="img" aria-label="Average top score and no-answer rate per day">
        <polyline fill="none" className="stroke-signal" strokeWidth="2" points={scoreLine} />
        <polyline fill="none" className="stroke-destructive" strokeWidth="1.5" strokeDasharray="3 3" points={zeroLine} />
        {[scoreLine, zeroLine].map((pts, k) =>
          pts.split(' ').filter(Boolean).map((pt) => {
            const [x, y] = pt.split(',');
            return <circle key={`${k}-${pt}`} cx={x} cy={y} r="3" className={k === 0 ? 'fill-signal' : 'fill-destructive'} />;
          }),
        )}
      </svg>
      <div className="mt-1 flex gap-4 text-micro text-steel">
        <span className="text-signal-ink">average match score</span>
        <span className="text-destructive">no-answer rate</span>
        <span className="ml-auto">{series[0]?.day} to {series[series.length - 1]?.day}</span>
      </div>
      </>)}
    </Panel>
  );
}

export function UsagePanel({ usage }: { usage: OverviewData['usage'] }) {
  if (!usage.available) return <Panel title="Usage and cost by agent"><NotAvailable reason={usage.reason} /></Panel>;
  return (
    <Panel title="Usage and cost by agent">
      {usage.agents.length === 0 ? (
        <p className="text-ui-text text-steel">No agent has searched knowledge in this period.</p>
      ) : (
        <>
          <table className="w-full text-micro">
            <thead><tr className="text-left text-meta uppercase text-steel"><th className="py-1.5 font-normal">Agent</th><th className="py-1.5 text-right font-normal">Searches</th><th className="py-1.5 text-right font-normal">Run cost</th></tr></thead>
            <tbody>
              {usage.agents.map((a) => (
                <tr key={a.agent} className="border-t border-line"><td className="py-1.5 text-ink">{a.agent}</td><td className="py-1.5 text-right tabular-nums">{n(a.searches)}</td><td className="py-1.5 text-right tabular-nums">{formatMoney(a.cost)}</td></tr>
              ))}
              <tr className="border-t border-line font-semibold"><td className="py-1.5">Total</td><td className="py-1.5 text-right tabular-nums">{n(usage.total_searches)}</td><td className="py-1.5 text-right tabular-nums">{formatMoney(sumDisplayedMoney(usage.agents.map((a) => a.cost)))}</td></tr>
            </tbody>
          </table>
          <p className="mt-2 text-micro text-steel">{usage.cost_note}</p>
        </>
      )}
    </Panel>
  );
}

/** How many retrieved passages the answers actually cited, and which documents are retrieved but never used. */
export function CitationsPanel({ citations }: { citations: OverviewData['citations'] }) {
  if (!citations.available) return <Panel title="Citation hit-rate"><NotAvailable reason={citations.reason} /></Panel>;
  if (citations.hit_rate == null) {
    return <Panel title="Citation hit-rate"><p className="text-ui-text text-steel">No answers used knowledge in this period yet.</p></Panel>;
  }
  return (
    <Panel title="Citation hit-rate">
      <Stat value={formatPct(citations.hit_rate)} label={`${n(citations.cited)} of ${n(citations.retrieved)} retrieved passages cited, across ${n(citations.runs)} ${citations.runs === 1 ? 'answer' : 'answers'}`} />
      <ul className="mt-3" data-testid="citation-by-source">
        {citations.by_source.map((s) => (
          <li key={s.source} className="flex items-center justify-between gap-2 border-t border-line py-1.5 text-micro">
            <span className="min-w-0 truncate text-ink">{s.source || 'Unknown source'}</span>
            <span className="tabular-nums text-steel">{n(s.cited)} / {n(s.retrieved)} · {formatPct(s.hit_rate)}</span>
          </li>
        ))}
      </ul>
      <h3 className="mb-1 mt-3 text-eyebrow uppercase text-steel">Retrieved, never cited</h3>
      {citations.never_cited.length === 0 ? (
        <p className="text-micro text-steel">Every retrieved document was cited at least once.</p>
      ) : (
        <ul data-testid="never-cited">
          {citations.never_cited.map((d) => (
            <li key={`${d.source}-${d.title}`} className="flex items-center justify-between gap-2 border-t border-line py-1.5 text-micro">
              <span className="min-w-0 truncate text-ink">{d.title}<span className="text-steel"> · {d.source}</span></span>
              <span className="tabular-nums text-steel">{n(d.retrieved)}x</span>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

export function MissedPanel({ missed }: { missed: OverviewData['missed'] }) {
  if (!missed.available) return <Panel title="Top missed queries"><NotAvailable reason={missed.reason} /></Panel>;
  return (
    <Panel title="Top missed queries">
      <p className="mb-2 text-micro text-steel">Searches with no result or only a weak match: the ones counted in the no-answer rate and weak matches above.</p>
      {missed.rows.length === 0 ? (
        <p className="text-ui-text text-steel">No searches came back empty or weak.</p>
      ) : (
        <ul>
          {missed.rows.map((q) => (
            <li key={`${q.source}-${q.query}`} className="flex items-center gap-2.5 border-b border-line py-2 last:border-b-0">
              <div className="min-w-0 flex-1">
                <span className="block whitespace-normal break-words text-ui-text text-ink [hyphens:none]" title={q.query}>&ldquo;{q.query}&rdquo;</span>
                <small className="block text-micro text-steel">
                  {q.count} {q.count === 1 ? 'time' : 'times'} · {q.top_score == null ? 'no results' : `best match ${q.top_score.toFixed(2)}`}
                </small>
              </div>
              <Button asChild size="sm" variant="outline">
                <Link to={`/knowledge/${encodeURIComponent(q.source)}/test?q=${encodeURIComponent(q.query)}`}>Test in playground</Link>
              </Button>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}
