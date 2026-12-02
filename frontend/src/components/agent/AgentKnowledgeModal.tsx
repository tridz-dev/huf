import { useEffect, useMemo, useState } from 'react';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import {
  Dialog,
  DialogDescription,
  DialogTitle,
} from '@/components/ui/dialog';
import {
  DialogScrollBody,
  DialogScrollContent,
  DialogScrollFooter,
  DialogScrollHeader,
} from '@/components/ui/dialog-scroll';
import { PresetSelector } from '@/components/builder';
import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from '@/components/ui/accordion';
import { KnowledgeSourcePicker } from './knowledge/KnowledgeSourcePicker';
import { KnowledgeAdvancedFields } from './knowledge/KnowledgeAdvancedFields';
import { useAttachableSources } from './knowledge/useAttachableSources';
import type { AgentKnowledgeRow } from '@/types/agent.types';

interface AgentKnowledgeModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSave: (row: AgentKnowledgeRow) => void;
  initialData?: AgentKnowledgeRow | null;
  onCreateNew?: () => void;
  /** Name shown in the subtitle. */
  agentName?: string;
  /** Sources this agent already links to (not selectable again). */
  attached?: string[];
  /** False when the agent is not saved yet, so the link is stored with it later. */
  savesImmediately?: boolean;
}

const MODE_PRESETS = [
  { value: 'Optional', label: 'Search when relevant', description: 'Looks it up only when a question needs it. Best for large sources.', recommended: true },
  { value: 'Mandatory', label: 'Always include', description: 'Adds it to every reply. Best for short, essential rules.' },
];

export function AgentKnowledgeModal({
  open,
  onOpenChange,
  onSave,
  initialData,
  onCreateNew,
  agentName,
  attached = [],
  savesImmediately = true,
}: AgentKnowledgeModalProps) {
  const [knowledgeSource, setKnowledgeSource] = useState('');
  const [mode, setMode] = useState<'Mandatory' | 'Optional'>('Optional');
  const [priority, setPriority] = useState(0);
  const [maxChunks, setMaxChunks] = useState(5);
  const [tokenBudget, setTokenBudget] = useState(2000);
  const [description, setDescription] = useState('');
  const { sources, loading, error: sourcesError, reload: reloadSources } = useAttachableSources(open);

  useEffect(() => {
    if (open && initialData) {
      setKnowledgeSource(initialData.knowledge_source);
      setMode(initialData.mode);
      setPriority(initialData.priority);
      setMaxChunks(initialData.max_chunks);
      setTokenBudget(initialData.token_budget);
      setDescription(initialData.description || '');
    } else if (open) {
      setKnowledgeSource('');
      setMode('Optional');
      setPriority(0);
      setMaxChunks(5);
      setTokenBudget(2000);
      setDescription('');
    }
  }, [open, initialData]);

  const isValid = useMemo(() => !!knowledgeSource, [knowledgeSource]);

  const handleSave = () => {
    if (!isValid) return;
    onSave({
      ...(initialData?.name ? { name: initialData.name } : {}),
      knowledge_source: knowledgeSource,
      mode,
      priority,
      max_chunks: maxChunks,
      token_budget: tokenBudget,
      description: description || undefined,
    });
    onOpenChange(false);
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogScrollContent className="sm:max-w-lg">
        <DialogScrollHeader>
          <DialogTitle>{initialData ? 'Edit knowledge source' : 'Add knowledge source'}</DialogTitle>
          <DialogDescription>
            Give {agentName || 'this agent'} a source it can answer from.
          </DialogDescription>
        </DialogScrollHeader>

        <DialogScrollBody className="space-y-4 py-2">
          <div className="space-y-2">
            <Label>Knowledge source *</Label>
            {!loading && sourcesError ? (
              <div role="alert" className="flex flex-col items-center gap-3 rounded-lg border border-dashed py-6 text-center">
                <p className="text-sm text-steel">Could not load your knowledge sources.</p>
                <Button type="button" size="sm" variant="outline" onClick={reloadSources}>
                  Try again
                </Button>
              </div>
            ) : !loading && sources.length === 0 ? (
              <div className="flex flex-col items-center gap-3 rounded-lg border border-dashed py-6 text-center">
                <p className="text-sm text-steel">No knowledge sources yet</p>
                {onCreateNew && (
                  <Button type="button" size="sm" onClick={onCreateNew}>
                    Create a new source
                  </Button>
                )}
              </div>
            ) : (
              <KnowledgeSourcePicker sources={sources} value={knowledgeSource} onChange={setKnowledgeSource} loading={loading}
                disabledReasons={Object.fromEntries(attached.filter((n) => n !== initialData?.knowledge_source).map((n) => [n, 'Already added to this agent.']))} />
            )}
            {sources.length > 0 && onCreateNew && (
              <Button type="button" variant="link" className="h-auto p-0 text-xs" onClick={onCreateNew}>
                Don't see it? Create a new source
              </Button>
            )}
          </div>

          <div className="space-y-2">
            <Label>How should the agent use it?</Label>
            <PresetSelector label="Knowledge mode" presets={MODE_PRESETS} value={mode}
              onChange={(v) => setMode(v as 'Mandatory' | 'Optional')} />
          </div>

          <div className="space-y-2">
            <Label htmlFor="knowledge-use-when">Use this when…</Label>
            <Textarea
              id="knowledge-use-when"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="the customer asks about order status, returns, refunds or delivery times."
              rows={2}
            />
            <p className="text-xs text-steel">Helps the agent decide when to search this source.</p>
          </div>

          <Accordion type="single" collapsible>
            <AccordionItem value="advanced" className="border-b-0">
              <AccordionTrigger className="text-sm">
                <span className="flex w-full items-center justify-between pr-2">
                  <span className="font-medium">Advanced budgets</span>
                  <span className="text-xs font-normal text-steel">Priority {priority} · {maxChunks} chunks · {tokenBudget.toLocaleString()} tokens</span>
                </span>
              </AccordionTrigger>
              <AccordionContent>
                <KnowledgeAdvancedFields
                  priority={priority}
                  maxChunks={maxChunks}
                  tokenBudget={tokenBudget}
                  onPriority={setPriority}
                  onMaxChunks={setMaxChunks}
                  onTokenBudget={setTokenBudget}
                />
              </AccordionContent>
            </AccordionItem>
          </Accordion>
        </DialogScrollBody>

        <DialogScrollFooter>
          <span className="mr-auto text-xs text-steel">{savesImmediately ? 'Saved to the agent immediately.' : 'Saved when you create the agent.'}</span>
          <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button type="button" onClick={handleSave} disabled={!isValid}>
            {initialData ? 'Update source' : 'Add source'}
          </Button>
        </DialogScrollFooter>
      </DialogScrollContent>
    </Dialog>
  );
}
