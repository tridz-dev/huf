import { useState } from 'react';
import { createRoot } from 'react-dom/client';
import '../src/index.css';
import { Sheet, SheetContent, SheetTitle } from '../src/components/ui/sheet';
import { ArtifactPreviewPane } from '../src/components/chat/artifacts/ArtifactPreviewPane';

const params = new URLSearchParams(window.location.search);
const state = params.get('state') ?? 'draft';
const layout = params.get('layout') ?? 'pane';
if (params.get('theme') === 'dark') document.documentElement.setAttribute('data-theme', 'midnight');

const artifact = { name: state, title: state === 'draft' ? 'Claim queue draft' : 'DeskAI canvas', artifact_type: 'text' };

function Chat() {
  return (
    <div className="flex min-w-0 flex-1 flex-col gap-3 bg-background p-6 text-ink">
      <p className="text-[13px] text-steel">Warranty Claim WC-0008</p>
      <div className="max-w-[60ch] rounded border border-line bg-paper p-3 text-[14px]">Add a queue section to the claims page.</div>
      <div className="max-w-[60ch] rounded border border-line bg-card p-3 text-[14px]">I drafted the change. Review it in the canvas before accepting.</div>
    </div>
  );
}

function App() {
  const [width, setWidth] = useState(Math.round(window.innerWidth * 0.42));
  const [open, setOpen] = useState(true);
  const pane = (mode: 'pane' | 'sheet') => (
    <ArtifactPreviewPane
      mode={mode}
      artifact={artifact}
      onClose={() => setOpen(false)}
      width={width}
      onWidthChange={setWidth}
      artifacts={[]}
      onSelectArtifact={() => {}}
    />
  );
  if (layout === 'sheet') {
    return (
      <>
        <Chat />
        <Sheet open={open} onOpenChange={setOpen}>
          <SheetContent side="bottom" hideClose aria-describedby={undefined} className="h-dvh max-h-dvh gap-0 rounded-none border-0 p-0">
            <SheetTitle className="sr-only">Canvas</SheetTitle>
            {pane('sheet')}
          </SheetContent>
        </Sheet>
      </>
    );
  }
  return (
    <div className="flex h-dvh bg-background">
      <Chat />
      {pane('pane')}
    </div>
  );
}

createRoot(document.getElementById('root')!).render(<App />);
