import { BookOpen, Plus, Search, TestTube2, Upload } from 'lucide-react';
import { CommandGroup, CommandItem } from '@/components/ui/command';
import { TONE_DOT } from '@/components/patterns';
import { cn } from '@/lib/utils';
import type { PaletteDot, SourceHit } from './knowledgePalette';

const DOT: Record<PaletteDot, string> = { ready: TONE_DOT.ready, attention: TONE_DOT.attention, error: TONE_DOT.error, off: TONE_DOT.off };

interface Props {
  hits: SourceHit[];
  query: string;
  canCreate: boolean;
  showNew: boolean;
  onGo: (url: string) => void;
}

const src = (name: string) => `/knowledge/${encodeURIComponent(name)}`;

/** Knowledge sources found by name, plus the verb-first actions for the best match (mockup c13). */
export function KnowledgePaletteGroups({ hits, query, canCreate, showNew, onGo }: Props) {
  const top = hits[0];
  return (
    <>
      {hits.length > 0 && (
        <CommandGroup forceMount heading={`Knowledge sources · ${hits.length}`}>
          {hits.map((h) => (
            <CommandItem className="gap-2" key={h.name} value={`knowledge source ${h.label} ${h.name}`} forceMount onSelect={() => onGo(src(h.name))}>
              <BookOpen className="h-4 w-4 shrink-0" strokeWidth={1.6} />
              <span className="truncate">{h.label}</span>
              <span aria-hidden="true" className={cn('h-1.5 w-1.5 shrink-0 rounded-full', DOT[h.dot])} />
              <span className="ml-auto shrink-0 text-xs text-steel">{h.status}</span>
            </CommandItem>
          ))}
        </CommandGroup>
      )}
      {(top || showNew) && (
        <CommandGroup forceMount heading="Knowledge actions">
          {top && (
            <>
              <CommandItem className="gap-2" value={`test ${top.label}`} forceMount onSelect={() => onGo(`${src(top.name)}/test`)}>
                <TestTube2 className="h-4 w-4 shrink-0" strokeWidth={1.6} />
                <span className="truncate">Test {top.label}</span>
                <span className="ml-auto shrink-0 text-xs text-steel">Run a sample query</span>
              </CommandItem>
              {canCreate && (
                <CommandItem className="gap-2" value={`add content to ${top.label}`} forceMount onSelect={() => onGo(`${src(top.name)}?upload=1`)}>
                  <Upload className="h-4 w-4 shrink-0" strokeWidth={1.6} />
                  <span className="truncate">Add content to {top.label}</span>
                  <span className="ml-auto shrink-0 text-xs text-steel">Upload, URL or paste</span>
                </CommandItem>
              )}
            </>
          )}
          {showNew && canCreate && (
            <CommandItem className="gap-2" value={`new knowledge source ${query}`} forceMount onSelect={() => onGo('/knowledge?new=1')}>
              <Plus className="h-4 w-4 shrink-0" strokeWidth={1.6} />
              <span>New knowledge source</span>
              <span className="ml-auto shrink-0 text-xs text-steel">Create and connect data</span>
            </CommandItem>
          )}
        </CommandGroup>
      )}
    </>
  );
}

/** `/knowledge <query>`: one item that opens the library already filtered. */
export function KnowledgeSlashItem({ query, onGo }: { query: string; onGo: (url: string) => void }) {
  return (
    <CommandGroup forceMount heading="Knowledge">
      <CommandItem value={`/knowledge ${query}`} forceMount
        onSelect={() => onGo(query ? `/knowledge?q=${encodeURIComponent(query)}` : '/knowledge')}>
        <Search className="h-4 w-4 shrink-0" strokeWidth={1.6} />
        <span className="truncate">{query ? <>Search knowledge for &ldquo;{query}&rdquo;</> : 'Open Knowledge'}</span>
        <span className="ml-auto shrink-0 text-xs text-steel">Filters the library</span>
      </CommandItem>
    </CommandGroup>
  )
}
