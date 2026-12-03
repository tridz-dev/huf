// @vitest-environment jsdom
// Added by the mutation audit (Track-Item: AUDIT-MUT-4). Each block names the mutant it kills.
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { readFileSync } from 'node:fs';
import { useEffect, useRef, useState } from 'react';
import { MemoryRouter } from 'react-router-dom';
import { beforeAll, describe, expect, it, vi } from 'vitest';
import { Slider } from '@/components/ui/slider';
import { Drawer, DrawerContent, DrawerDescription, DrawerTitle } from '@/components/ui/drawer';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog';
import { Sheet, SheetContent, SheetDescription, SheetTitle } from '@/components/ui/sheet';
import { MultiSelectCombobox } from '@/components/ui/multi-select-combobox';
import { UploadPanel } from '@/components/knowledge/import/UploadPanel';
import { VariantFields } from '@/components/knowledge/playground/PlaygroundControls';
import { DEFAULT_VARIANT } from '@/components/knowledge/playground/playgroundLogic';
import { SourceImportProgress, importDoneText } from '@/components/knowledge/source/SourceImportProgress';
import { PageFrame } from '@/layouts/PageFrame';
import { UnifiedLayout } from '@/layouts/UnifiedLayout';

globalThis.ResizeObserver ??= class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver;
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() } }));
vi.mock('@/components/app-sidebar', () => ({ AppSidebar: () => null }));
vi.mock('@/components/ApprovalsBell', () => ({ ApprovalsBell: () => null }));
vi.mock('@/components/ExecutionApprovalsBell', () => ({ ExecutionApprovalsBell: () => null }));
vi.mock('@/contexts/PermissionsContext', () => ({ usePermissions: () => ({ hasCapability: () => true }) }));
const polled = vi.hoisted(() => ({ data: null as unknown }));
vi.mock('@/components/knowledge/import/useIngestionPolling', async (orig) => ({
  ...(await orig<object>()),
  useIngestionPolling: () => ({ data: polled.data, refresh: vi.fn(), retry: vi.fn(), lostMessage: null }),
}));

beforeAll(() => {
  window.matchMedia ??= ((q: string) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {}, dispatchEvent: () => false, onchange: null })) as unknown as typeof window.matchMedia;
});

const src = (p: string) => readFileSync(`${process.cwd()}/src/${p}`, 'utf8');
const file = (n: string) => new File(['x'], n);

describe('UploadPanel announcer (kills percent, rejected-count and uploading-filter mutants)', () => {
  it('announces the average progress of files still uploading', () => {
    render(<UploadPanel staged={[{ id: '1', file: file('a.pdf'), progress: 40 }]} allowedExtensions={['.pdf']} onChange={vi.fn()} />);
    expect(screen.getByTestId('progress-announcer')).toHaveTextContent('Uploading files: 40%');
  });
  it('counts a rejected file as failed, not as still uploading', () => {
    render(<UploadPanel staged={[{ id: '1', file: file('a.pdf'), rejected: 'Too big' }]} allowedExtensions={['.pdf']} onChange={vi.fn()} />);
    expect(screen.getByTestId('progress-announcer')).toHaveTextContent('0 files ready, 1 failed.');
  });
  it('a rejected file with a stale progress value is not "uploading"', () => {
    render(<UploadPanel staged={[{ id: '1', file: file('a.pdf'), rejected: 'Too big', progress: 10 }]} allowedExtensions={['.pdf']} onChange={vi.fn()} />);
    expect(screen.getByTestId('progress-announcer')).toHaveTextContent('0 files ready, 1 failed.');
  });
});

describe('search mode arrows (kills backward, wraparound and guard mutants)', () => {
  const setup = (mode: 'vector' | 'keyword' | 'hybrid') => {
    const onChange = vi.fn();
    render(<VariantFields v={{ ...DEFAULT_VARIANT, mode }} onChange={onChange} idPrefix="a" supported={null} scoreMax={1} />);
    return onChange;
  };
  it('ArrowLeft selects the previous mode and wraps from the first to the last', () => {
    const first = setup('vector');
    const ids = screen.getAllByTestId(/^a-mode-/).map((e) => e.getAttribute('data-testid')!.replace('a-mode-', ''));
    fireEvent.keyDown(screen.getByTestId(`a-mode-${ids[0]}`), { key: 'ArrowLeft' });
    expect(first).toHaveBeenCalledWith(expect.objectContaining({ mode: ids[ids.length - 1] }));
  });
  it('ArrowRight on the last mode wraps to the first', () => {
    const onChange = setup('hybrid');
    const all = screen.getAllByTestId(/^a-mode-/).map((e) => e.getAttribute('data-testid')!.replace('a-mode-', ''));
    fireEvent.keyDown(screen.getByTestId(`a-mode-${all[all.length - 1]}`), { key: 'ArrowRight' });
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ mode: all[0] }));
  });
  it('ignores arrows that do not come from a mode button', () => {
    const onChange = setup('keyword');
    fireEvent.keyDown(screen.getByRole('radiogroup', { name: 'Search mode' }), { key: 'ArrowRight' });
    expect(onChange).not.toHaveBeenCalled();
  });
  it('ignores other keys', () => {
    const onChange = setup('vector');
    fireEvent.keyDown(screen.getByTestId('a-mode-keyword'), { key: 'a' });
    expect(onChange).not.toHaveBeenCalled();
  });
  it('speaks the min score as Off at zero', () => {
    setup('vector');
    expect(screen.getAllByRole('slider').some((s) => s.getAttribute('aria-valuetext') === 'Off')).toBe(true);
  });
});

describe('import completion renders in the live region (kills announcer-branch mutants)', () => {
  const data = (status: string, c: Record<string, number>) => ({ ingestion: { status, total_items: 3 }, counts: { indexed: 0, error: 0, skipped: 0, total: 3, ...c } });
  it('omits the skipped part when none were skipped', () => {
    expect(importDoneText(data('Completed', { indexed: 3 }) as never)).toBe('Import finished: 3 indexed, 0 failed.');
  });
  it('announces the finished result with no progress row', () => {
    polled.data = data('Completed', { indexed: 2, error: 1 });
    render(<SourceImportProgress ingestion="i" onFinished={vi.fn()} onViewDetails={vi.fn()} />);
    expect(screen.getByTestId('progress-announcer')).toHaveTextContent('Import finished: 2 indexed, 1 failed.');
  });
  it('announces running progress next to the progress row', () => {
    polled.data = data('Running', { indexed: 1 });
    render(<SourceImportProgress ingestion="i" onFinished={vi.fn()} onViewDetails={vi.fn()} />);
    expect(screen.getByTestId('progress-announcer')).toHaveTextContent('Importing: 30%');
  });
});

describe('drawer and sheet restore focus like dialog', () => {
  const cases = [
    ['Drawer', (open: boolean, set: (o: boolean) => void) => (
      <Drawer open={open} onOpenChange={set}><DrawerContent><DrawerTitle>T</DrawerTitle><DrawerDescription>d</DrawerDescription></DrawerContent></Drawer>
    )],
    ['Sheet', (open: boolean, set: (o: boolean) => void) => (
      <Sheet open={open} onOpenChange={set}><SheetContent><SheetTitle>T</SheetTitle><SheetDescription>d</SheetDescription></SheetContent></Sheet>
    )],
  ] as const;
  for (const [name, view] of cases) {
    it(`${name} returns focus to the opener`, async () => {
      function Probe() {
        const [open, setOpen] = useState(false);
        return (<><button data-testid="opener" onClick={() => setOpen(true)}>open</button>{view(open, setOpen)}</>);
      }
      render(<Probe />);
      const opener = screen.getByTestId('opener');
      opener.focus();
      fireEvent.click(opener);
      await screen.findByRole('dialog');
      fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' });
      await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
      await waitFor(() => expect(document.activeElement).toBe(opener));
    });
  }
  it('does not steal focus when something else already took it', async () => {
    function Probe() {
      const [open, setOpen] = useState(false);
      const other = useRef<HTMLButtonElement>(null);
      useEffect(() => { if (!open) other.current?.focus(); }, [open]);
      return (
        <>
          <button data-testid="opener" onClick={() => setOpen(true)}>open</button>
          <button data-testid="other" ref={other}>other</button>
          <Dialog open={open} onOpenChange={setOpen}><DialogContent><DialogTitle>T</DialogTitle><DialogDescription>d</DialogDescription></DialogContent></Dialog>
        </>
      );
    }
    render(<Probe />);
    const opener = screen.getByTestId('opener');
    opener.focus();
    fireEvent.click(opener);
    await screen.findByRole('dialog');
    fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    await act(async () => { await new Promise((r) => setTimeout(r, 20)); });
    expect(document.activeElement).toBe(screen.getByTestId('other'));
  });
});

describe('combobox and slider naming props', () => {
  it('forwards id and aria-labelledby to the trigger', () => {
    render(<><span id="lbl">Pick</span><MultiSelectCombobox options={[{ value: 'a', label: 'A' }]} values={[]} id="trig" aria-labelledby="lbl" /></>);
    const t = screen.getByRole('combobox', { name: 'Pick' });
    expect(t.id).toBe('trig');
  });
  it('uses defaultValue for the thumbs when uncontrolled', () => {
    render(<Slider min={0} max={9} defaultValue={[2, 7]} aria-label="Range" valueText={(v) => `v${v}`} />);
    expect(screen.getAllByRole('slider').map((s) => s.getAttribute('aria-valuetext'))).toEqual(['v2', 'v7']);
  });
  it('gives every thumb of a range the name', () => {
    render(<Slider min={0} max={9} value={[2, 7]} aria-label="Range" />);
    expect(screen.getAllByRole('slider', { name: 'Range' })).toHaveLength(2);
  });
  it('falls back to min for the spoken value', () => {
    render(<Slider min={5} max={9} aria-label="S" valueText={(v) => `v${v}`} />);
    expect(screen.getByRole('slider').getAttribute('aria-valuetext')).toBe('v5');
  });
});

describe('PageFrame wrapMeta', () => {
  const show = (wrap: boolean) =>
    render(
      <MemoryRouter initialEntries={['/x']}>
        <UnifiedLayout><PageFrame title="T" meta={<em data-testid="m">meta</em>} wrapMeta={wrap}>rows</PageFrame></UnifiedLayout>
      </MemoryRouter>,
    );
  it('lets the meta wrap and the bar grow', () => {
    show(true);
    const wrapper = screen.getByTestId('m').parentElement!;
    expect(wrapper.className).not.toMatch(/truncate/);
    expect(wrapper.closest('div.shrink-0')!.className).toMatch(/min-h-\[52px\]/);
    expect(wrapper.closest('div.shrink-0')!.className).not.toMatch(/(^|\s)h-\[52px\]/);
  });
  it('keeps the fixed bar and truncation by default', () => {
    show(false);
    const wrapper = screen.getByTestId('m').parentElement!;
    expect(wrapper.className).toMatch(/truncate/);
    expect(wrapper.closest('div.shrink-0')!.className).toMatch(/(^|\s)h-\[52px\]/);
  });
});

// Static contract checks for pages too heavy to mount here (data hooks, router, stores).
describe('contrast and heading structure stay in the source', () => {
  const files = [
    'components/knowledge/KnowledgeTabs.tsx',
    'components/knowledge/library/LibrarySummaryBar.tsx',
    'components/knowledge/problems/ProblemsView.tsx',
  ];
  it('no white text on the ink or destructive fills', () => {
    for (const f of files) expect(src(f), f).not.toMatch(/bg-(ink|destructive)[^"'`]*text-white/);
  });
  it('overview and needs-attention pages start with a named h1', () => {
    expect(src('components/knowledge/overview/KnowledgeOverviewPage.tsx')).toMatch(/<h1 className="sr-only">Knowledge overview<\/h1>/);
    expect(src('components/knowledge/problems/KnowledgeProblemsPage.tsx')).toMatch(/<h1 className="sr-only">Needs attention<\/h1>/);
  });
  it('source cards use h2 and the ingestion actions column has a name', () => {
    expect(src('components/knowledge/library/SourceCard.tsx')).toMatch(/<h2 [^>]*>[\s\S]*<\/h2>/);
    expect(src('components/knowledge/library/SourceCard.tsx')).not.toMatch(/<\/?h3/);
    expect(src('components/knowledge/overview/HealthIngestion.tsx')).toMatch(/<span className="sr-only">Actions<\/span>/);
  });
  it('the playground source picker is named', () => {
    expect(src('components/knowledge/playground/PlaygroundControls.tsx')).toMatch(/aria-label="Sources"/);
  });
});
