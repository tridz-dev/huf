/**
 * Knowledge section of the Abilities tab (mockup c10).
 *
 * - Every row: status pill + one reason line (never a coloured side accent).
 * - Turn off (switch) keeps the link, greyed; Remove is a separate explicit button.
 * - A failed source gets an amber "agent will skip it" note with a Fix link.
 * - Sources pulled in by a skill are listed read-only, tagged with the skill.
 * - One budget line: how many sources apply and which setting wins.
 */
import { useId, useState } from 'react';
import { AlertTriangle, BookOpen, Edit, Info, Plus, Trash2 } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import { Switch } from '@/components/ui/switch';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { FormSection, PresetSelector } from '@/components/builder';
import { OverflowMenu } from '@/components/patterns';
import { cn } from '@/lib/utils';
import type { AgentKnowledgeRow } from '@/types/agent.types';
import type { InheritedKnowledge } from '../knowledge/useInheritedKnowledge';

export type KnowledgeState = 'ready' | 'failed' | 'empty' | 'updating' | 'attention';
export interface KnowledgeStatus { state: KnowledgeState; text?: string; detail?: string }

const PILL: Record<KnowledgeState, { variant: 'pill-success' | 'pill-danger' | 'pill-warning' | 'pill-info'; text: string }> = {
  ready: { variant: 'pill-success', text: 'Ready' },
  failed: { variant: 'pill-danger', text: 'Failed to index' },
  empty: { variant: 'pill-warning', text: 'Empty' },
  updating: { variant: 'pill-info', text: 'Updating' },
  attention: { variant: 'pill-warning', text: 'Needs attention' },
};

const MODE_PRESETS = [
  { value: 'Optional', label: 'Search when relevant', description: 'Looks things up only when a question needs it', recommended: true },
  { value: 'Mandatory', label: 'Always include', description: 'Added to every answer' },
];
export const knowledgeModeLabel = (mode: string) => (mode === 'Mandatory' ? 'Always include' : 'Search when relevant');
const isOff = (ks: AgentKnowledgeRow) => ks.enabled === 0;
const sourceHref = (name: string) => `/knowledge/${encodeURIComponent(name)}`;

export interface KnowledgeSectionProps {
  knowledgeSources: AgentKnowledgeRow[];
  /** Keyed by knowledge source name. Missing = no status pill. */
  knowledgeStatus?: Record<string, KnowledgeStatus>;
  inherited?: InheritedKnowledge[];
  /** Agent-level cap on knowledge tokens per answer (Advanced > max knowledge tokens). */
  agentTokenCap?: number;
  onAdd: () => void;
  onEdit: (index: number) => void;
  onRemove: (index: number) => void;
  onToggle?: (index: number, enabled: boolean) => void;
  onCreate?: () => void;
  onModeChange?: (index: number, mode: AgentKnowledgeRow['mode']) => void;
}

function StatusLines({ st, fallback }: { st?: KnowledgeStatus; fallback: string }) {
  if (!st) return <p className="text-micro text-steel">{fallback}</p>;
  const pill = PILL[st.state];
  return (
    <div className="mt-0.5 flex flex-wrap items-center gap-2">
      <Badge variant={pill.variant}>{st.text ?? pill.text}</Badge>
      <span className="text-micro text-steel">{st.detail ?? fallback}</span>
    </div>
  );
}

function FixNote({ name }: { name: string }) {
  return (
    <div role="note" className="mt-2 flex flex-wrap items-center gap-2 rounded-md bg-warning-tint px-3 py-1.5 text-micro text-ink">
      <AlertTriangle aria-hidden="true" className="h-3.5 w-3.5 shrink-0 text-warning" />
      <span>The agent will skip this source until it is fixed.</span>
      <Link to={sourceHref(name)} className="ml-auto font-medium underline underline-offset-2">Fix source</Link>
    </div>
  );
}

export function KnowledgeSection(p: KnowledgeSectionProps) {
  const [modeIndex, setModeIndex] = useState<number | null>(null);
  const budgetId = useId();
  const editing = modeIndex !== null ? p.knowledgeSources[modeIndex] : undefined;
  const inherited = p.inherited ?? [];
  const active = p.knowledgeSources.filter((k) => !isOff(k));
  const skipped = active.filter((k) => p.knowledgeStatus?.[k.knowledge_source]?.state === 'failed').length;
  const working = active.length - skipped + inherited.length;
  const chunks = Math.max(0, ...active.map((k) => k.max_chunks || 0));
  const total = p.knowledgeSources.length + inherited.length;

  return (
    <FormSection
      title="Knowledge"
      description="Documents it can answer from."
      actions={<Button type="button" size="sm" variant="outline" onClick={p.onAdd}><Plus className="mr-1.5 h-4 w-4" />Add knowledge</Button>}
    >
      {total === 0 ? (
        <div className="rounded-lg border border-dashed border-line p-6 text-center">
          <p className="text-ui-text text-steel">No knowledge yet. Add a source so it can answer from your documents.</p>
          {p.onCreate && <Button type="button" variant="ghost" size="sm" className="mt-2" onClick={p.onCreate}>Create a new source</Button>}
        </div>
      ) : (
        <div className="rounded-lg border border-line">
          {p.knowledgeSources.map((ks, i) => {
            const st = p.knowledgeStatus?.[ks.knowledge_source];
            const off = isOff(ks);
            const failed = st?.state === 'failed' && !off;
            return (
              <div key={ks.name || `ks-${i}`} data-testid="toggle-row" data-state={off ? 'off' : 'on'}
                className={cn('border-b border-line px-4 py-3 last:border-b-0', failed && 'bg-warning-tint/40')}>
                <div className={cn('flex items-center gap-2 sm:gap-3', off && 'opacity-60')}>
                  <BookOpen aria-hidden="true" className="h-4 w-4 shrink-0 text-steel" />
                  <div className="min-w-0 flex-1">
                    <Label htmlFor={`${budgetId}-${i}`} className="break-words font-medium text-ink">{ks.knowledge_source}</Label>
                    <p className="text-micro text-steel">{off ? 'Turned off. Kept linked, not used.' : knowledgeModeLabel(ks.mode)}</p>
                    {!off && <StatusLines st={st} fallback="" />}
                  </div>
                  <OverflowMenu label={`More actions for ${ks.knowledge_source}`} items={[
                    { label: 'Change mode', icon: BookOpen, onSelect: () => setModeIndex(i), disabled: !p.onModeChange },
                    { label: 'Edit', icon: Edit, onSelect: () => p.onEdit(i) },
                  ]} />
                  <Button type="button" variant="outline" size="sm" aria-label={`Remove ${ks.knowledge_source}`} onClick={() => p.onRemove(i)}>
                    <Trash2 className="h-3.5 w-3.5 sm:mr-1" /><span className="hidden sm:inline">Remove</span>
                  </Button>
                  <Switch id={`${budgetId}-${i}`} checked={!off} aria-label={`Use ${ks.knowledge_source}`}
                    onCheckedChange={(on) => p.onToggle?.(i, on)} disabled={!p.onToggle} />
                </div>
                {failed && <FixNote name={ks.knowledge_source} />}
              </div>
            );
          })}
          {inherited.map((k) => {
            const st = p.knowledgeStatus?.[k.knowledgeSource];
            return (
              <div key={`${k.skill}:${k.knowledgeSource}`} data-testid="inherited-row" className="flex flex-wrap items-center gap-3 border-b border-line bg-paper-deep/40 px-4 py-3 last:border-b-0">
                <BookOpen aria-hidden="true" className="h-4 w-4 shrink-0 text-steel" />
                <div className="min-w-0 flex-1 basis-40">
                  <p className="flex min-w-0 flex-wrap items-center gap-2 break-words font-medium text-ink">
                    {k.knowledgeSource}
                    <Badge variant="pill-info">Inherited from skill: {k.skillLabel}</Badge>
                  </p>
                  <p className="text-micro text-steel">{k.mode === 'Mandatory' ? 'Always on while the skill is enabled' : 'Searched when the skill is enabled'}</p>
                  {st && <StatusLines st={st} fallback="" />}
                </div>
                <Link to={`/skills/${encodeURIComponent(k.skill)}`} className="text-micro text-steel underline underline-offset-2">Edit on skill</Link>
              </div>
            );
          })}
        </div>
      )}

      {total > 0 && (
        <p id={budgetId} data-testid="knowledge-budget" className="flex items-start gap-2 rounded-lg border border-dashed border-line px-3 py-2 text-micro text-steel">
          <Info aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>
            <b className="font-medium text-ink">
              Knowledge budget: {working} {working === 1 ? 'source' : 'sources'} working{skipped ? `, ${skipped} skipped` : ''}
              {chunks ? `, up to ${chunks} passages each` : ''}.
            </b>{' '}
            At most {(p.agentTokenCap || 4000).toLocaleString()} tokens of knowledge per answer
            {p.agentTokenCap ? ' (agent setting)' : ' (default)'}. That cap wins over a source's own limits; skills can only lower it.
          </span>
        </p>
      )}
      {total > 0 && p.onCreate && (
        <Button type="button" variant="ghost" size="sm" onClick={p.onCreate}>Create a new source</Button>
      )}

      <Dialog open={editing !== undefined} onOpenChange={(o) => { if (!o) setModeIndex(null); }}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>How should it use {editing?.knowledge_source}?</DialogTitle>
            <DialogDescription>You can change this any time.</DialogDescription>
          </DialogHeader>
          {editing && modeIndex !== null && (
            <PresetSelector label="Knowledge mode" presets={MODE_PRESETS} value={editing.mode}
              onChange={(v) => { p.onModeChange?.(modeIndex, v as AgentKnowledgeRow['mode']); setModeIndex(null); }} />
          )}
        </DialogContent>
      </Dialog>
    </FormSection>
  );
}
