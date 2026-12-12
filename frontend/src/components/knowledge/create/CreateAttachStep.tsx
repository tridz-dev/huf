import { useEffect, useState } from 'react';
import { getAgents } from '@/services/agentApi';
import { cn } from '@/lib/utils';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import type { AgentDoc } from '@/types/agent.types';

export type AttachMode = 'Optional' | 'Mandatory';

const ATTACH_MODES: Array<{ key: AttachMode; title: string; badge?: string; hint: string }> = [
  { key: 'Optional', title: 'Search on demand', badge: 'Recommended', hint: 'The agent decides when to look things up and cites sources. Best for large or mixed content.' },
  { key: 'Mandatory', title: 'Always include', hint: 'Top passages are added to every message. Best for short, always-relevant policies.' },
];

interface Props {
  agent: string;
  onAgent: (a: string) => void;
  mode: AttachMode;
  onMode: (m: AttachMode) => void;
  /** Agent the flow was launched from; the picker is fixed to it. */
  lockedAgent?: boolean;
}

/** Step 5: choose an agent and how it uses the source. Both optional; "Finish" without an agent just keeps the source. */
export function CreateAttachStep({ agent, onAgent, mode, onMode, lockedAgent }: Props) {
  const [agents, setAgents] = useState<AgentDoc[] | null>(null);
  useEffect(() => {
    getAgents()
      .then((l) => setAgents(Array.isArray(l) ? l : l.items))
      .catch(() => setAgents([]));
  }, []);

  return (
    <div className="space-y-5" data-testid="create-attach-step">
      <div className="space-y-1.5">
        <Label htmlFor="attach-agent">Agent</Label>
        <Select value={agent || undefined} onValueChange={onAgent} disabled={lockedAgent}>
          <SelectTrigger id="attach-agent" data-testid="attach-agent">
            <SelectValue placeholder={agents === null ? 'Loading agents' : agents.length ? 'Choose an agent (optional)' : 'No agents yet'} />
          </SelectTrigger>
          <SelectContent>
            {(agents ?? []).map((a) => (
              <SelectItem key={a.name} value={a.name}>
                {a.agent_name || a.name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <p className="text-xs text-steel">Skip this to keep the source on its own. You can attach it later from any agent.</p>
      </div>
      <div role="radiogroup" aria-label="How the agent uses it" className="grid gap-3 sm:grid-cols-2">
        {ATTACH_MODES.map((m) => (
          <button
            key={m.key}
            type="button"
            role="radio"
            aria-checked={mode === m.key}
            data-testid={`attach-mode-${m.key}`}
            onClick={() => onMode(m.key)}
            className={cn('rounded-xl border bg-card p-3 text-left transition-colors', mode === m.key ? 'border-signal ring-1 ring-signal' : 'border-border hover:border-steel-soft')}
          >
            <span className="flex items-center gap-2 text-sm font-semibold text-ink">
              {m.title}
              {m.badge && <em className="rounded-full bg-signal/10 px-1.5 py-px text-meta font-semibold not-italic text-signal-ink">{m.badge}</em>}
            </span>
            <span className="mt-1 block text-xs text-steel">{m.hint}</span>
          </button>
        ))}
      </div>
    </div>
  );
}
