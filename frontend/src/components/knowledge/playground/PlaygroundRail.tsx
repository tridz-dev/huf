/** Right rail: diagnostics, token preview of what the agent sees, A vs B, Apply to agent. */
import { displaySnippet } from '@/lib/knowledge/displaySnippet';
import { useEffect, useState } from 'react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import {
  applySearchSettings,
  getAttachedAgents,
  type AttachedAgent,
  type PlaygroundResponse,
  type SearchMode,
} from '@/services/knowledge/insightsApi';
import { clipAtWord, compareRuns, plural, summarizeRun, MODE_LABEL, type Variant } from './playgroundLogic';

const n = (v: number) => v.toLocaleString();

function Kv({ k, v, warn }: { k: string; v: string; warn?: boolean }) {
  return (
    <div className="flex justify-between py-0.5 text-micro text-steel">
      <span>{k}</span>
      <b className={warn ? 'font-medium text-warning' : 'font-medium text-ink'}>{v}</b>
    </div>
  );
}

function Heading({ children, value }: { children: string; value?: string }) {
  return (
    <div className="mb-1.5 flex items-center justify-between text-eyebrow uppercase text-steel">
      <span>{children}</span>
      {value && <span className="font-mono text-meta text-ink">{value}</span>}
    </div>
  );
}

export function Diagnostics({ run }: { run: PlaygroundResponse | null }) {
  if (!run) return <p className="text-micro text-steel">Diagnostics appear after a run.</p>;
  const { stats, diagnostics } = run;
  const note = stats.per_source.find((s) => s.mode_note)?.mode_note;
  return (
    <div data-testid="diagnostics">
      <Kv k="Latency" v={`${n(stats.latency_ms)} ms`} />
      <Kv k="Returned to agent" v={n(run.results.length)} />
      <Kv k="Dropped by min score" v={n(stats.dropped_by_min_score)} warn={stats.dropped_by_min_score > 0} />
      <Kv k="Dropped by filter" v={n(stats.dropped_by_filter)} />
      {note && <Kv k="Mode" v={note} warn />}
      {stats.per_source.filter((s) => s.skipped).map((s) => (
        <p key={s.source} className="mt-1 text-micro text-warning">
          {s.source}: {stats.skip_labels[s.source] ?? s.skipped}
        </p>
      ))}
      {diagnostics.map((d) => (
        <p key={d.source} className="mt-1 text-micro text-steel">{d.source}: {d.reason}</p>
      ))}
    </div>
  );
}

export function TokenPreview({ run }: { run: PlaygroundResponse | null }) {
  const tp = run?.token_preview;
  if (!tp) return <p className="text-micro text-steel">The agent view appears after a run.</p>;
  const pct = (t: number) => `${Math.min(100, (t / tp.budget) * 100)}%`;
  const shades = ['fill-ink', 'fill-signal', 'fill-signal/60', 'fill-signal/30'];
  return (
    <div data-testid="token-preview">
      <Heading>Sent to the agent</Heading>
      <pre className="max-h-24 overflow-hidden whitespace-pre-wrap break-words rounded-lg bg-paper-deep p-2 font-mono text-meta text-steel [mask-image:linear-gradient(to_bottom,black_70%,transparent)]">
        {tp.segments.filter((s) => s.included).slice(0, 3).map((s) => `[${s.rank}] ${clipAtWord(displaySnippet(s.text), 120)}`).join('\n') || 'Nothing would be sent.'}
      </pre>
      <details className="mt-1.5 text-micro text-steel" data-testid="token-details">
        <summary className="cursor-pointer select-none">Technical details</summary>
        <div className="mt-1">
          <div className="flex justify-between"><span>Tokens sent</span><b className="font-mono font-medium text-ink">{`${n(tp.used)} / ${n(tp.budget)}`}</b></div>
      <svg className="my-1.5 block h-2.5 w-full" preserveAspectRatio="none" role="img" aria-label={`${tp.used} of ${tp.budget} tokens used`}>
        <rect width="100%" height="100%" rx="5" className="fill-line" />
        {tp.segments.filter((s) => s.included).map((s, i, all) => (
          <rect
            key={s.rank}
            x={`${all.slice(0, i).reduce((sum, x) => sum + parseFloat(pct(x.tokens)), 0)}%`}
            width={pct(s.tokens)}
            height="100%"
            className={shades[(s.rank - 1) % shades.length]}
          />
        ))}
      </svg>
          <p className="mt-1">Estimated at 4 characters per token.</p>
        </div>
      </details>
    </div>
  );
}

export function CompareAB({ a, b, va, vb }: { a: PlaygroundResponse; b: PlaygroundResponse; va: Variant; vb: Variant }) {
  const sa = summarizeRun(a.results);
  const sb = summarizeRun(b.results);
  const cmp = compareRuns(a.results, b.results);
  const label = (v: Variant) => (v.mode ? MODE_LABEL[v.mode] : 'Default');
  return (
    <div data-testid="compare-ab">
      <Heading>A vs B</Heading>
      <div className="flex items-center gap-2 py-0.5 text-micro">
        <span className="flex h-4 w-4 items-center justify-center rounded-full bg-ink font-mono text-meta text-panel">A</span>
        {label(va)} · {plural(sa.count, 'passage')}{sa.avg != null && ` · avg ${sa.avg.toFixed(2)}`}
      </div>
      <div className="flex items-center gap-2 py-0.5 text-micro">
        <span className="flex h-4 w-4 items-center justify-center rounded-full bg-signal font-mono text-meta text-panel">B</span>
        {label(vb)} · {plural(sb.count, 'passage')}{sb.avg != null && ` · avg ${sb.avg.toFixed(2)}`}
      </div>
      <Kv k="Shared passages" v={n(cmp.shared)} />
      <Kv k="Only in B" v={cmp.onlyB.length ? `${cmp.onlyB.length} (${cmp.onlyB.map((c) => c.score.toFixed(2)).join(', ')})` : '0'} />
      <Kv k="Only in A" v={n(cmp.onlyA.length)} />
    </div>
  );
}

/** The button names setup A only when a second setup is on screen. */
export function applyLabel(comparing: boolean): string {
  return comparing ? 'Use setup A for the agent' : 'Use these settings for the agent';
}

export function ApplyToAgent({ knowledgeSource, variant, canApply, comparing = false }: { knowledgeSource: string; variant: Variant; canApply: boolean; comparing?: boolean }) {
  const [agents, setAgents] = useState<AttachedAgent[] | null>(null);
  const [agent, setAgent] = useState('');
  const [saving, setSaving] = useState(false);
  useEffect(() => {
    let alive = true;
    getAttachedAgents(knowledgeSource)
      .then((rows) => {
        if (!alive) return;
        setAgents(rows);
        setAgent(rows[0]?.agent ?? '');
      })
      .catch(() => alive && setAgents([]));
    return () => {
      alive = false;
    };
  }, [knowledgeSource]);

  if (agents === null) return null;
  if (!agents.length) return <p className="text-micro text-steel">No agent you can edit uses this source yet.</p>;
  const current = agents.find((x) => x.agent === agent);
  const apply = async () => {
    setSaving(true);
    try {
      await applySearchSettings({ agent, knowledgeSource, topK: variant.topK, minScore: variant.minScore, mode: variant.mode as SearchMode | null });
      toast.success(`Applied to ${current?.label ?? agent}`);
    } catch (e) {
      toast.error(getFrappeErrorMessage(e) || 'Could not apply these settings');
    } finally {
      setSaving(false);
    }
  };
  return (
    <div className="flex flex-col gap-2" data-testid="apply-to-agent">
      {agents.length > 1 && (
        <Select value={agent} onValueChange={setAgent}>
          <SelectTrigger aria-label="Agent"><SelectValue /></SelectTrigger>
          <SelectContent>{agents.map((x) => <SelectItem key={x.agent} value={x.agent}>{x.label}</SelectItem>)}</SelectContent>
        </Select>
      )}
      <Button type="button" onClick={apply} disabled={!canApply || saving}>
        {saving ? 'Applying' : applyLabel(comparing)}
      </Button>
      <p className="text-center text-micro text-steel">{current?.label} · updates results to return, minimum score and search mode</p>
    </div>
  );
}

export interface PlaygroundRailProps {
  knowledgeSource: string;
  runA: PlaygroundResponse | null;
  runB: PlaygroundResponse | null;
  a: Variant;
  b: Variant;
  canWrite: boolean;
  compare?: boolean;
}

export function PlaygroundRail({ knowledgeSource, runA, runB, a, b, canWrite, compare = false }: PlaygroundRailProps) {
  return (
    <div className="flex h-full flex-col gap-4 p-4">
      <div>
        <Heading>Diagnostics</Heading>
        <Diagnostics run={runA} />
      </div>
      <TokenPreview run={runA} />
      {runA && runB && <CompareAB a={runA} b={runB} va={a} vb={b} />}
      <div className="mt-auto">
        <ApplyToAgent knowledgeSource={knowledgeSource} variant={a} canApply={canWrite} comparing={compare && !!runB} />
      </div>
    </div>
  );
}
