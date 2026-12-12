/** Left pane of the retrieval playground: query, sources, mode, results to return, min score, document filter, compare. */
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label as FieldLabel } from '@/components/ui/label';
import { Slider } from '@/components/ui/slider';
import { Switch } from '@/components/ui/switch';
import { Textarea } from '@/components/ui/textarea';
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group';
import { MultiSelectCombobox } from '@/components/ui/multi-select-combobox';
import type { SearchMode } from '@/services/knowledge/insightsApi';
import { MAX_QUERY_CHARS, MODE_LABEL, type Variant } from './playgroundLogic';
import { fmtThreshold, sliderScale, sourceMeta, type SourceMeta } from './scoreScale';
import { effectiveMode } from './effectiveMode';
import type { PlaygroundState } from './usePlayground';

const MODES: SearchMode[] = ['vector', 'keyword', 'hybrid'];

function Label({ children, value }: { children: string; value?: string }) {
  return (
    <div className="mb-1.5 flex items-center justify-between text-eyebrow uppercase text-steel">
      <span>{children}</span>
      {value && <span className="font-mono text-meta text-ink">{value}</span>}
    </div>
  );
}

export function VariantFields({ v, onChange, idPrefix, supported, scoreMax, appliedMode = null, meta = null, multiSource = false }: { v: Variant; onChange: (v: Variant) => void; idPrefix: string; supported: SearchMode[] | null; scoreMax: number; appliedMode?: SearchMode | null; meta?: SourceMeta | null; multiSource?: boolean }) {
  const modes = meta?.supportedModes ?? supported;
  const scale = sliderScale(multiSource ? null : meta?.kind ?? null, scoreMax);
  const suggested = multiSource ? null : meta?.suggestedMin ?? null;
  // With no explicit pick the backend chooses; show the mode it actually ran so one segment is always selected.
  const shown = effectiveMode(v.mode, appliedMode, multiSource ? supported : modes);
  return (
    <div className="space-y-3">
      <div>
        <Label>Mode</Label>
        <ToggleGroup
          type="single"
          value={shown ?? ''}
          onValueChange={(m) => {
            // Radix sends '' when the selected item is clicked again. Never drop back to an implicit
            // default here (the button would stay lit while Run sends null); the clicked mode becomes the pick. Reset clears it.
            const next = (m || shown) as SearchMode | null;
            if (next && next !== v.mode) onChange({ ...v, mode: next });
          }}
          className="w-full"
          aria-label="Search mode"
          onKeyDown={(e) => {
            // APG radio group: arrows select as well as move focus.
            const step = e.key === 'ArrowRight' || e.key === 'ArrowDown' ? 1 : e.key === 'ArrowLeft' || e.key === 'ArrowUp' ? -1 : 0;
            if (!step) return;
            const at = MODES.indexOf(((e.target as HTMLElement).closest('[data-testid]')?.getAttribute('data-testid') ?? '').replace(`${idPrefix}-mode-`, '') as SearchMode);
            if (at < 0) return;
            const next = MODES[(at + step + MODES.length) % MODES.length];
            if (next !== v.mode) onChange({ ...v, mode: next });
          }}
        >
          {MODES.map((m) => {
            // Each backend runs only its native mode; with several sources the mix is real, so all stay enabled.
            const off = !multiSource && !!modes?.length && !modes.includes(m);
            const tip = off ? `This source only supports ${modes!.map((x) => MODE_LABEL[x]).join(', ')}` : undefined;
            return (
              <span key={m} className={m === 'hybrid' ? 'flex flex-[2]' : 'flex flex-1'} title={tip}>
                <ToggleGroupItem value={m} disabled={off} className="flex-1 whitespace-nowrap border border-line px-2 data-[state=on]:border-ink data-[state=on]:bg-ink data-[state=on]:text-paper" data-testid={`${idPrefix}-mode-${m}`}>
                  {MODE_LABEL[m]}
                </ToggleGroupItem>
              </span>
            );
          })}
        </ToggleGroup>
        {!multiSource && modes && v.mode && !modes.includes(v.mode) && (
          <p className="mt-1 text-micro text-steel">This source runs {modes.length ? modes.map((s) => MODE_LABEL[s]).join(', ') : 'its default mode'} only.</p>
        )}
      </div>
      <div className="grid grid-cols-2 gap-3">
        <div>
          <Label value={String(v.topK)}>Results to return</Label>
          <Slider min={1} max={20} step={1} value={[v.topK]} onValueChange={([k]) => onChange({ ...v, topK: k })} aria-label="Results to return" />
        </div>
        <div>
          <Label value={v.minScore == null ? 'Off' : (scale.decimals === 3 ? v.minScore.toFixed(3) : fmtThreshold(v.minScore))}>Min score</Label>
          <Slider
            min={0}
            max={scale.max}
            step={scale.step}
            value={[v.minScore ?? 0]}
            onValueChange={([s]) => onChange({ ...v, minScore: s === 0 ? null : s })}
            aria-label="Min score"
            valueText={(x) => (x === 0 ? 'Off' : x.toFixed(scoreMax > 1 ? 1 : 2))}
          />
          {suggested != null && v.minScore !== suggested && (
            <p className="mt-1.5 flex flex-wrap items-center gap-1.5 text-micro text-steel" data-testid={`${idPrefix}-suggested-min`}>
              <span className="whitespace-nowrap">Suggested minimum: <span className="font-mono text-ink">{fmtThreshold(suggested)}</span></span>
              <Button type="button" size="sm" variant="outline" className="px-2 text-micro" onClick={() => onChange({ ...v, minScore: suggested })}>
                Apply
              </Button>
            </p>
          )}
        </div>
      </div>
    </div>
  );
}

export interface PlaygroundControlsProps {
  state: PlaygroundState;
  sourceOptions: Array<{ value: string; label: string }>;
  /** Modes the primary source's backend runs, or null before the first run. */
  supportedModes: SearchMode[] | null;
  /** 1 for similarity scores; the top score rounded up when the backend scores open-ended (keyword/BM25). */
  scoreMax: number;
}

export function PlaygroundControls({ state: s, sourceOptions, supportedModes, scoreMax }: PlaygroundControlsProps) {
  const appliedModeA = s.runA?.stats.per_source[0]?.mode_applied ?? null;
  const appliedModeB = s.runB?.stats.per_source[0]?.mode_applied ?? null;
  const multiSource = s.sources.length > 1;
  const metaA = sourceMeta(s.runA, s.sources[0]);
  const metaB = sourceMeta(s.runB ?? s.runA, s.sources[0]);
  const onSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    void s.run();
  };
  return (
    <form onSubmit={onSubmit} className="flex h-full flex-col gap-4 p-4" aria-label="Playground settings">
      <div>
        <Label value={`${s.query.length} / ${MAX_QUERY_CHARS}`}>Query</Label>
        <Textarea
          value={s.query}
          onChange={(e) => s.setQuery(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) s.run();
          }}
          rows={3}
          maxLength={MAX_QUERY_CHARS}
          placeholder="Ask what an agent would ask"
          aria-label="Query"
          data-testid="playground-query"
        />
      </div>
      <div>
        <Label value={`${s.sources.length} of ${sourceOptions.length}`}>Sources</Label>
        <MultiSelectCombobox
          options={sourceOptions}
          values={s.sources}
          onValuesChange={(v) => s.setSources(v.length ? v : s.sources)}
          aria-label="Sources"
          placeholder="Choose sources"
          searchPlaceholder="Find a source"
          wrapLabels
        />
      </div>
      <VariantFields v={s.a} onChange={s.setA} idPrefix="a" supported={supportedModes} appliedMode={appliedModeA} scoreMax={scoreMax} meta={metaA} multiSource={multiSource} />
      <div>
        <Label>Document filter</Label>
        <Input
          value={s.documentFilter}
          onChange={(e) => s.setDocumentFilter(e.target.value)}
          placeholder="Name contains"
          aria-label="Document name contains"
        />
      </div>
      <div className="rounded-lg border border-line bg-paper-deep p-3">
        <div className="flex items-center justify-between">
          <FieldLabel htmlFor="compare-b" className="text-ui-text font-medium text-ink">Compare with a second setup</FieldLabel>
          <Switch id="compare-b" checked={s.compare} onCheckedChange={s.setCompare} />
        </div>
        {s.compare && (
          <div className="mt-3">
            <VariantFields v={s.b} onChange={s.setB} idPrefix="b" supported={supportedModes} appliedMode={appliedModeB} scoreMax={scoreMax} meta={metaB} multiSource={multiSource} />
          </div>
        )}
      </div>
      <div className="mt-auto flex gap-2">
        <Button type="submit" className="flex-1" disabled={s.running || !s.query.trim()} data-testid="run-test">
          {s.running ? 'Running' : 'Run test'}
        </Button>
        <Button type="button" variant="outline" onClick={s.reset}>
          Reset
        </Button>
      </div>
    </form>
  );
}
