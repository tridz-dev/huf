import { useState } from 'react';
import { createRoot } from 'react-dom/client';
import '../src/index.css';
import { ArtifactPreviewPane } from '../src/components/chat/artifacts/ArtifactPreviewPane';
import { PhoneCanvasLayout, type PhoneCanvasView } from '../src/components/chat/artifacts/PhoneCanvasLayout';

const params = new URLSearchParams(window.location.search);
const state = params.get('state') ?? 'draft';
const layout = params.get('layout') ?? 'pane';
if (params.get('theme') === 'dark') document.documentElement.setAttribute('data-theme', 'midnight');

const artifact = { name: state, title: state === 'draft' ? 'Claim queue draft' : 'DeskAI canvas', artifact_type: 'text' };

const LONG_DRAFT =
  'Please add a queue section to the claims page, group open claims by owner, show age in days, sort oldest first, and keep the existing heading. Also check that the intro reads well on a phone before I accept anything, and tell me which fields you changed.';

function Chat() {
  return (
    <div className="flex min-h-0 min-w-0 flex-1 flex-col bg-background text-ink" data-testid="harness-chat">
      <div className="flex flex-1 flex-col gap-3 overflow-y-auto p-4 md:p-6">
        <p className="text-[13px] text-steel">Warranty Claim WC-0008</p>
        <div className="max-w-[60ch] rounded border border-line bg-paper p-3 text-[14px]">Add a queue section to the claims page.</div>
        <div className="max-w-[60ch] rounded border border-line bg-card p-3 text-[14px]">I drafted the change. Review it in the canvas before accepting.</div>
      </div>
      <form className="flex-none border-t border-line bg-paper p-3" onSubmit={(e) => e.preventDefault()}>
        <label htmlFor="harness-composer" className="sr-only">Message</label>
        <textarea
          id="harness-composer"
          defaultValue={LONG_DRAFT}
          rows={3}
          aria-describedby="harness-composer-cue"
          className="h-[calc(5*1.25rem+1.5rem)] w-full resize-none rounded border border-line bg-card p-3 text-[14px] leading-5 text-ink sm:h-[calc(3*1.25rem+1.5rem)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        />
        <div className="mt-2 flex items-center justify-between gap-2">
          <span id="harness-composer-cue" className="text-[12px] text-steel">Long draft: scroll the box to read it all</span>
          <button type="submit" className="min-h-11 rounded bg-primary px-4 text-[14px] font-medium text-primary-foreground">Send</button>
        </div>
      </form>
    </div>
  );
}

function App() {
  const [width, setWidth] = useState(Math.round(window.innerWidth * 0.42));
  const [open, setOpen] = useState(true);
  const [view, setView] = useState<PhoneCanvasView>((params.get('view') as PhoneCanvasView) ?? 'canvas');
  const pane = (mode: 'pane' | 'sheet') => (
    <ArtifactPreviewPane
      mode={mode}
      artifact={artifact}
      onClose={() => setOpen(false)}
      onBack={() => setView('chat')}
      width={width}
      onWidthChange={setWidth}
      artifacts={[]}
      onSelectArtifact={() => {}}
    />
  );
  if (layout === 'sheet') {
    return (
      <div className="bg-background" style={{ height: "100dvh" }}>
        <PhoneCanvasLayout
          view={view}
          onViewChange={setView}
          canvasTitle={artifact.title}
          chat={<Chat />}
          canvas={open ? pane('sheet') : null}
        />
      </div>
    );
  }
  return (
    <div className="flex bg-background" style={{ height: "100dvh" }}>
      <Chat />
      {open && pane('pane')}
    </div>
  );
}
createRoot(document.getElementById('root')!).render(<App />);
