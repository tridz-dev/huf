import { useCallback, useEffect, useMemo, useState, type RefObject } from 'react';
import { Hash } from 'lucide-react';
import { cn } from '@/lib/utils';
import { detectMention, filterSources, insertMention, unlinkedMentions, type MentionTrigger } from './mentionParse';
import type { KnownSource } from './useAgentKnows';

interface Props {
  textareaRef: RefObject<HTMLTextAreaElement | null>;
  value: string;
  onChange: (next: string) => void;
  sources: KnownSource[];
}

/**
 * `#` source picker for a composer textarea. Type `#` (or `#ref`) to list the agent's sources;
 * choosing one inserts `#[Name]`, and the answer then comes only from that source (enforced server side).
 * Keys are handled on the textarea itself before React sees them, so Enter picks instead of sending.
 */
export function SourceMention({ textareaRef, value, onChange, sources }: Props) {
  const [caret, setCaret] = useState(0);
  const [index, setIndex] = useState(0);
  const [dismissed, setDismissed] = useState<number | null>(null);
  const trigger: MentionTrigger | null = useMemo(() => (sources.length ? detectMention(value, caret) : null), [value, caret, sources.length]);
  const open = !!trigger && dismissed !== trigger.start;
  const items = useMemo(() => (trigger ? filterSources(sources, trigger.query) : []), [sources, trigger]);

  useEffect(() => { setIndex(0); }, [trigger?.query]);

  const sync = useCallback(() => setCaret(textareaRef.current?.selectionStart ?? 0), [textareaRef]);

  const choose = useCallback((name: string) => {
    const el = textareaRef.current;
    if (!el || !trigger) return;
    const out = insertMention(value, el.selectionStart ?? caret, trigger, name);
    onChange(out.value);
    window.setTimeout(() => { el.focus(); el.setSelectionRange(out.caret, out.caret); setCaret(out.caret); }, 0);
  }, [textareaRef, trigger, value, caret, onChange]);

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.addEventListener('keyup', sync);
    el.addEventListener('click', sync);
    el.addEventListener('input', sync);
    return () => { el.removeEventListener('keyup', sync); el.removeEventListener('click', sync); el.removeEventListener('input', sync); };
  }, [textareaRef, sync]);

  useEffect(() => {
    const el = textareaRef.current;
    if (!el || !open) return;
    const onKey = (e: KeyboardEvent) => {
      if (!items.length && e.key !== 'Escape') return;
      if (e.key === 'ArrowDown') { e.preventDefault(); e.stopPropagation(); setIndex((i) => (i + 1) % items.length); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); e.stopPropagation(); setIndex((i) => (i - 1 + items.length) % items.length); }
      else if (e.key === 'Enter' || e.key === 'Tab') { e.preventDefault(); e.stopPropagation(); choose(items[index].name); }
      else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); setDismissed(trigger?.start ?? null); }
    };
    el.addEventListener('keydown', onKey);
    return () => el.removeEventListener('keydown', onKey);
  }, [textareaRef, open, items, index, choose, trigger?.start]);

  const unlinked = useMemo(() => (sources.length ? unlinkedMentions(value, sources) : []), [value, sources]);
  if (!open) {
    if (!unlinked.length) return null;
    return (
      <p role="status" data-testid="unlinked-mention" className="px-1 pb-2 text-micro text-steel">
        This agent is not linked to {unlinked.map((n) => `"${n}"`).join(', ')}, so it will not search {unlinked.length > 1 ? 'those sources' : 'that source'}.
        Link {unlinked.length > 1 ? 'them' : 'it'} in the agent&apos;s knowledge settings, or remove the # mention.
      </p>
    );
  }
  return (
    <div className="relative h-0">
      <div role="listbox" aria-label="Knowledge sources" data-testid="source-mention"
        className="absolute bottom-2 left-2 z-20 w-72 max-w-[calc(100vw-2rem)] overflow-hidden rounded-lg border border-line bg-panel shadow-lg">
        <p className="px-3 pb-1 pt-2 font-mono text-micro uppercase tracking-wide text-steel">Sources · type to filter</p>
        {items.length === 0 ? (
          <p className="px-3 py-2 text-micro text-steel">No source matches &ldquo;{trigger?.query}&rdquo;.</p>
        ) : items.map((s, i) => (
          <button key={s.name} type="button" role="option" aria-selected={i === index}
            onMouseDown={(e) => { e.preventDefault(); choose(s.name); }} onMouseEnter={() => setIndex(i)}
            className={cn('flex w-full items-center gap-2 px-3 py-1.5 text-left text-ui-text', i === index && 'bg-paper-deep')}>
            <Hash aria-hidden="true" className="h-3.5 w-3.5 shrink-0 text-signal-ink" />
            <span className="min-w-0 flex-1 truncate">{s.name}</span>
            <span className="shrink-0 text-micro text-steel">{s.via ? `via ${s.via}` : s.mode === 'Mandatory' ? 'Always on' : 'Searched'}</span>
          </button>
        ))}
      </div>
    </div>
  );
}
