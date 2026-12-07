/**
 * ArtifactPreviewPane — right-docked pane that previews a durable document
 * artifact in place, instead of opening `/artifact/:name` in a new tab.
 *
 * This is intentionally a thin host: document rendering is delegated to
 * `DocumentPreview` (frontend/src/components/chat/DocumentPreview.tsx), which
 * already knows how to fetch and sandbox-render a saved Artifact's HTML by
 * name. This component owns the pane chrome (header, title, close button,
 * quick-switcher dropdown) and layout, plus the drag-to-resize handle on its
 * left edge.
 *
 * Visual cues and the resize mechanism are borrowed from `RightSidebar.tsx`
 * (border-l, bg-card, header + scrollable body; mouse-move drag-resize
 * pattern around RightSidebar.tsx:49,64-82) without depending on it — that
 * component is Flow Canvas-specific and unrelated to chat.
 */
import { useCallback, useEffect, useState } from 'react';
import { ArrowLeft, X } from 'lucide-react';
import { ArtifactPaneBody } from './ArtifactPaneBody';
import { FOCUS_INSET } from './deskai/DeskAiArtifactView';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import type { ArtifactPaneTarget } from '@/components/chat/useArtifactPane';
import type { ArtifactListItem } from '@/services/artifactPanelApi';

export interface ArtifactPreviewPaneProps {
  /** Artifact to preview, or null when the pane should be hidden. */
  artifact: ArtifactPaneTarget | null;
  onClose: () => void;
  /** Current pane width in px, owned by `useArtifactPane`. */
  width: number;
  onWidthChange: (px: number) => void;
  /**
   * All artifacts in the conversation (shared with `ArtifactsPanel` via
   * `useConversationArtifacts` — see ChatPageV2.tsx). Filtered here to
   * document/markdown types for the quick-switcher, since those are the
   * only types this pane can render.
   */
  artifacts: ArtifactListItem[];
  onSelectArtifact: (artifact: ArtifactPaneTarget) => void;
  /** `sheet` fills a phone-sized full-height sheet: no resize handle, large touch targets, a Back control. */
  mode?: 'pane' | 'sheet';
  /** Sheet only: return to chat while keeping the canvas available. Defaults to `onClose`. */
  onBack?: () => void;
}

const KEY_STEP = 24;

export function ArtifactPreviewPane({
  artifact,
  onClose,
  width,
  onWidthChange,
  artifacts,
  onSelectArtifact,
  mode = 'pane',
  onBack,
}: ArtifactPreviewPaneProps) {
  const isSheet = mode === 'sheet';
  const [isResizing, setIsResizing] = useState(false);
  const [kindLabel, setKindLabel] = useState<string | null>(null);
  const artifactName = artifact?.name;
  useEffect(() => setKindLabel(null), [artifactName]);

  const handleMouseDown = useCallback((e: React.MouseEvent) => {
    e.preventDefault();
    setIsResizing(true);
  }, []);

  useEffect(() => {
    if (!isResizing) return;
    const handleMouseMove = (e: MouseEvent) => {
      // Handle is on the pane's left edge, so width grows as the pointer
      // moves left (mirrors RightSidebar.tsx's `window.innerWidth - e.clientX`).
      onWidthChange(window.innerWidth - e.clientX);
    };
    const handleMouseUp = () => setIsResizing(false);
    // Without this, dragging the handle sweeps a text selection across the
    // chat transcript and the document preview underneath it.
    const previousUserSelect = document.body.style.userSelect;
    document.body.style.userSelect = 'none';
    document.addEventListener('mousemove', handleMouseMove);
    document.addEventListener('mouseup', handleMouseUp);
    return () => {
      document.body.style.userSelect = previousUserSelect;
      document.removeEventListener('mousemove', handleMouseMove);
      document.removeEventListener('mouseup', handleMouseUp);
    };
  }, [isResizing, onWidthChange]);

  const handleKeyDown = useCallback(
    (e: React.KeyboardEvent) => {
      // The pane is docked right: ArrowLeft widens it, ArrowRight narrows it.
      if (e.key === 'ArrowLeft') onWidthChange(width + KEY_STEP);
      else if (e.key === 'ArrowRight') onWidthChange(width - KEY_STEP);
      else return;
      e.preventDefault();
    },
    [onWidthChange, width]
  );

  if (!artifact) {
    return null;
  }

  const documentArtifacts = artifacts;

  return (
    <div
      className={
        isSheet
          ? 'relative flex h-full w-full flex-col bg-paper'
          : 'relative flex h-full shrink-0 flex-col border-l border-line bg-paper'
      }
      style={isSheet ? undefined : { width }}
    >
      {!isSheet && (
        <div
          role="separator"
          aria-orientation="vertical"
          aria-label="Resize canvas"
          aria-valuenow={Math.round(width)}
          tabIndex={0}
          className="absolute left-0 top-0 bottom-0 z-10 w-1.5 cursor-col-resize transition-colors hover:bg-primary/50 focus-visible:bg-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          onMouseDown={handleMouseDown}
          onKeyDown={handleKeyDown}
        />
      )}

      <div className="flex h-chat-header flex-none items-center gap-2.5 border-b border-line px-3.5">
        {isSheet && (
          <button
            type="button"
            onClick={onBack ?? onClose}
            aria-label="Back to chat"
            className={`-ml-2 inline-flex min-h-11 min-w-11 items-center justify-center rounded text-steel hover:text-ink ${FOCUS_INSET}`}
          >
            <ArrowLeft className="size-4" />
          </button>
        )}
        {documentArtifacts.length > 1 ? (
          <Select
            value={artifact.name}
            onValueChange={(name) => {
              const next = documentArtifacts.find((a) => a.name === name);
              if (next) {
                onSelectArtifact({
                  name: next.name,
                  title: next.title,
                  artifact_type: next.artifact_type,
                });
              }
            }}
          >
            <SelectTrigger className="h-auto min-w-0 flex-none max-w-[60%] border-none bg-transparent p-0 text-[13px] font-medium shadow-none focus:ring-0">
              <SelectValue placeholder="Document preview">
                <span className="truncate">{artifact.title || 'Document preview'}</span>
              </SelectValue>
            </SelectTrigger>
            <SelectContent>
              {documentArtifacts.map((a) => (
                <SelectItem key={a.name} value={a.name}>
                  {a.title || a.artifact_type}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        ) : (
          <h2 className="min-w-0 flex-none max-w-[60%] truncate text-[13px] font-medium">
            {artifact.title || 'Document preview'}
          </h2>
        )}
        <span className="font-mono text-[11px] uppercase text-steel-soft" data-testid="canvas-kind-badge">
          {kindLabel ?? artifact.artifact_type}
        </span>
        <span className="flex-1" />
        <button
          type="button"
          onClick={onClose}
          aria-label="Close preview"
          className={`inline-flex min-h-11 min-w-11 items-center justify-center rounded text-steel hover:text-ink ${FOCUS_INSET}`}
        >
          <X className="size-4" />
        </button>
      </div>

      <div className="flex-1 overflow-y-auto">
        <ArtifactPaneBody key={artifact.name} name={artifact.name} artifactType={artifact.artifact_type} onKind={setKindLabel} />
      </div>
    </div>
  );
}

export default ArtifactPreviewPane;
