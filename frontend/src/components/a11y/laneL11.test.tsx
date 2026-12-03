// @vitest-environment jsdom
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { readFileSync } from 'node:fs';
import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { Slider } from '@/components/ui/slider';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog';
import { MultiSelectCombobox } from '@/components/ui/multi-select-combobox';
import { UploadPanel } from '@/components/knowledge/import/UploadPanel';
import { VariantFields } from '@/components/knowledge/playground/PlaygroundControls';
import { DEFAULT_VARIANT } from '@/components/knowledge/playground/playgroundLogic';
import { SourceDocuments } from '@/components/knowledge/source/SourceDocuments';
import { importDoneText } from '@/components/knowledge/source/SourceImportProgress';

globalThis.ResizeObserver ??= class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver;
vi.mock('@/components/knowledge/source/inputsApi', () => ({ bulkDeleteInputs: vi.fn(), getInputChunks: vi.fn(() => new Promise(() => undefined)), CHUNKS_PAGE_SIZE: 10 }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() } }));

describe('D1 slider thumbs are named', () => {
  it('gives each thumb the name and value text', () => {
    render(<Slider min={0} max={1} step={0.05} value={[0]} aria-label="Min score" valueText={(v) => (v === 0 ? 'Off' : String(v))} />);
    const thumb = screen.getByRole('slider', { name: 'Min score' });
    expect(thumb).toHaveAttribute('aria-valuetext', 'Off');
  });
  it('supports aria-labelledby', () => {
    render(<><span id="l">Chunk size</span><Slider min={0} max={9} value={[3]} aria-labelledby="l" /></>);
    expect(screen.getByRole('slider', { name: 'Chunk size' })).toBeTruthy();
  });
});

describe('D2 combobox name', () => {
  it('uses aria-label on the trigger', () => {
    render(<MultiSelectCombobox options={[{ value: 'a', label: 'A' }]} values={[]} aria-label="Sources" />);
    expect(screen.getByRole('combobox', { name: 'Sources' })).toBeTruthy();
  });
});

describe('D3 dropzone name contains its visible text', () => {
  it('label-in-name', () => {
    render(<UploadPanel staged={[]} allowedExtensions={['.pdf']} onChange={vi.fn()} />);
    const visible = 'Drop files anywhere here, or choose files';
    expect(screen.getByRole('button', { name: new RegExp(visible) })).toBeTruthy();
  });
  it('announces ready and failed counts and names the progress bar', () => {
    const f = (n: string) => new File(['x'], n);
    const staged = [
      { id: '1', file: f('a.pdf'), uploaded: 'a.pdf' },
      { id: '2', file: f('b.pdf'), failed: 'Could not read' },
      { id: '3', file: f('c.pdf'), progress: 40 },
    ];
    const { rerender } = render(<UploadPanel staged={staged} allowedExtensions={['.pdf']} onChange={vi.fn()} />);
    expect(screen.getByRole('progressbar', { name: 'Uploading c.pdf' })).toBeTruthy();
    rerender(<UploadPanel staged={staged.slice(0, 2)} allowedExtensions={['.pdf']} onChange={vi.fn()} />);
    expect(screen.getByTestId('progress-announcer')).toHaveTextContent('1 file ready, 1 failed.');
  });
});

describe('D4 documents list has only li children', () => {
  it('wraps the import slot in a list item', () => {
    render(
      <SourceDocuments
        knowledgeSource="ks" inputs={[]} loading={false} counts={{ total: 1, ready: 1, failed: 0, skipped: 0, inProgress: 0 }}
        filter="all" onFilterChange={vi.fn()} onAddContent={vi.fn()} onFiles={vi.fn()} onRetried={vi.fn()} onReprocess={vi.fn()} onRemove={vi.fn()}
        slot={<div data-testid="slot">progress</div>}
      />,
    );
    expect(screen.getByTestId('slot').parentElement?.tagName).toBe('LI');
  });
});

describe('D8 focus returns after a controlled dialog closes', () => {
  it('restores focus to the opener', async () => {
    function Probe() {
      const [open, setOpen] = useState(false);
      return (
        <>
          <button data-testid="opener" onClick={() => setOpen(true)}>open</button>
          <Dialog open={open} onOpenChange={setOpen}>
            <DialogContent><DialogTitle>T</DialogTitle><DialogDescription>d</DialogDescription></DialogContent>
          </Dialog>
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
    await waitFor(() => expect(document.activeElement).toBe(opener));
  });
});

describe('D9 arrows select the search mode', () => {
  it('ArrowRight selects the next mode', () => {
    const onChange = vi.fn();
    render(<VariantFields v={{ ...DEFAULT_VARIANT, mode: 'vector' }} onChange={onChange} idPrefix="a" supported={null} scoreMax={1} />);
    fireEvent.keyDown(screen.getByTestId('a-mode-vector'), { key: 'ArrowRight' });
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ mode: 'keyword' }));
  });
});

describe('D10 import completion is announced', () => {
  const data = (status: string, c: Record<string, number>) => ({ ingestion: { status }, counts: { indexed: 0, error: 0, skipped: 0, total: 0, ...c } }) as never;
  it('reads failed counts', () => {
    expect(importDoneText(data('Completed', { indexed: 8, error: 2, skipped: 1 }))).toBe('Import finished: 8 indexed, 2 failed, 1 skipped.');
    expect(importDoneText(data('Cancelled', { indexed: 1 }))).toMatch(/^Import stopped/);
    expect(importDoneText(data('Running', {}))).toBeNull();
  });
});

describe('D11 source header can wrap', () => {
  it('does not force the status line to one row', () => {
    const src = readFileSync(`${process.cwd()}/src/components/knowledge/source/SourceFrame.tsx`, 'utf8');
    expect(src).not.toMatch(/flex-nowrap/);
    expect(src).toMatch(/wrapMeta/);
  });
});

describe('D7/D12 theme token contrast (WCAG AA)', () => {
  const css = readFileSync(`${process.cwd()}/src/index.css`, 'utf8');
  const block = (t: string) => css.slice(css.indexOf(`[data-theme="${t}"] {`)).split('\n  }')[0];
  const tok = (b: string, n: string) => b.match(new RegExp(`--${n}:\\s*(#[0-9A-Fa-f]{6})`))?.[1] as string;
  const lum = (h: string) => {
    const c = [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16) / 255).map((x) => (x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4));
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
  };
  const ratio = (a: string, b: string) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
  for (const t of ['summer', 'morning']) {
    it(`${t}: steel, good, signal-ink, destructive pass 4.5 on paper and paper-deep`, () => {
      const b = block(t);
      for (const fg of ['steel', 'good', 'signal-ink', 'destructive']) for (const bg of ['paper', 'paper-deep']) {
        expect(ratio(tok(b, fg), tok(b, bg)), `${fg} on ${bg}`).toBeGreaterThanOrEqual(4.5);
      }
    });
  }
  it('midnight: destructive fill with its foreground passes 4.5', () => {
    const b = block('midnight');
    expect(ratio(tok(b, 'destructive'), tok(b, 'destructive-foreground'))).toBeGreaterThanOrEqual(4.5);
  });
});
void act;
