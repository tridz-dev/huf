/**
 * OutputsCard — spec section 28.2's in-transcript replacement for the old
 * permanent right-hand `ArtifactsPanel` list. Produced files now surface as a
 * card at the end of the transcript instead of a fixed w-80 column, so they
 * read as part of the conversation rather than a standing shell chrome.
 */
import { useState } from 'react';
import { ChevronRight, type LucideIcon } from 'lucide-react';
import { getArtifactIcon } from '@/components/chat/ArtifactsPanel';
import type { ArtifactPaneTarget } from '@/components/chat/useArtifactPane';
import type { ArtifactListItem } from '@/services/artifactPanelApi';
import { cn } from '@/lib/utils';

export interface OutputsCardProps {
  artifacts: ArtifactListItem[];
  onOpenArtifact: (target: ArtifactPaneTarget) => void;
  activeArtifactName?: string;
}

const EXPANDED_KEY = 'huf-chat-outputs-expanded';

function readExpanded(): boolean {
  try {
    return window.sessionStorage.getItem(EXPANDED_KEY) === '1';
  } catch {
    return false;
  }
}

function writeExpanded(expanded: boolean) {
  try {
    window.sessionStorage.setItem(EXPANDED_KEY, expanded ? '1' : '0');
  } catch {
    // Storage can be blocked; the card then simply starts collapsed each time.
  }
}

export function OutputsCard({ artifacts, onOpenArtifact, activeArtifactName }: OutputsCardProps) {
  // Collapsed by default (one line); the choice is remembered for this browser session.
  const [expanded, setExpanded] = useState(readExpanded);
  if (artifacts.length === 0) {
    return null;
  }
  const toggle = () => {
    setExpanded((prev) => {
      writeExpanded(!prev);
      return !prev;
    });
  };

  return (
    <div className="flex flex-col gap-1 rounded-md border border-line p-2.5">
      <button
        type="button"
        onClick={toggle}
        aria-expanded={expanded}
        aria-label={`Outputs, ${artifacts.length} ${artifacts.length === 1 ? 'file' : 'files'}`}
        className="flex min-h-8 items-center gap-2 rounded-sm text-left text-xs text-steel"
      >
        <ChevronRight className={cn('size-[13px] shrink-0 transition-transform', expanded && 'rotate-90')} aria-hidden="true" />
        <span className="font-medium text-ink">Outputs</span>
        {artifacts.length}
      </button>
      {expanded && artifacts.map((artifact) => {
        const Icon: LucideIcon = getArtifactIcon(artifact.artifact_type);
        const isActive = artifact.name === activeArtifactName;
        return (
          <button
            key={artifact.name}
            type="button"
            onClick={() =>
              onOpenArtifact({
                name: artifact.name,
                title: artifact.title,
                artifact_type: artifact.artifact_type,
              })
            }
            className={cn(
              'flex h-chat-row w-full items-center gap-2 rounded-sm px-1 text-left text-ui-text',
              isActive ? 'bg-paper-deep text-ink' : 'text-steel'
            )}
          >
            <Icon className={cn('size-[15px] shrink-0', isActive ? 'text-steel' : 'text-steel-soft')} />
            <span className="truncate">{artifact.title || artifact.artifact_type}</span>
          </button>
        );
      })}
    </div>
  );
}

export default OutputsCard;
