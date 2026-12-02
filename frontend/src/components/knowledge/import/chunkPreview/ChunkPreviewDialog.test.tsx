// @vitest-environment jsdom
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ChunkPreview } from '@/services/knowledge/previewApi';
import { ChunkPreviewDialog } from './ChunkPreviewDialog';
import { previewErrorMessage } from './useChunkPreview';

const previewChunks = vi.hoisted(() => vi.fn());
vi.mock('@/services/knowledge/previewApi', () => ({ previewChunks }));

const noText: ChunkPreview = {
  no_text: true, chunks: [], total_chunks: 0, total_tokens: 0, character_count: 0, chunk_size: 512, chunk_overlap: 50,
  source_chunk_size: 512, source_chunk_overlap: 50, used_ocr: false, ocr_available: true, truncated: false,
};

beforeAll(() => {
  globalThis.ResizeObserver ??= class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver;
});
beforeEach(() => previewChunks.mockReset());

function renderDialog() {
  return render(
    <ChunkPreviewDialog
      open knowledgeSource="src" items={[{ id: 'f1', label: 'scan.pdf', file: 'file-1' }]}
      onBack={() => {}} onCancel={() => {}} onIndex={() => {}}
    />,
  );
}

describe('ChunkPreviewDialog OCR states', () => {
  it('offers OCR for a scanned file, then says OCR found nothing and blocks Index', async () => {
    previewChunks.mockResolvedValue(noText);
    renderDialog();
    const button = await screen.findByRole('button', { name: 'Read with OCR' });
    expect(screen.getByTestId('no-text-warning')).toBeInTheDocument();
    await userEvent.click(button);
    expect(await screen.findByTestId('ocr-no-text')).toHaveTextContent('OCR found no readable text either');
    expect(screen.queryByRole('button', { name: /Read with OCR|Reading/ })).toBeNull();
    expect(previewChunks).toHaveBeenLastCalledWith(expect.objectContaining({ file: 'file-1', use_ocr: true }));
    expect(screen.getByTestId('preview-index')).toBeDisabled();
  });

  it('explains how to enable OCR when no model is set up', async () => {
    previewChunks.mockResolvedValue({ ...noText, ocr_available: false });
    renderDialog();
    await waitFor(() => expect(screen.getByTestId('no-text-warning')).toHaveTextContent('unless an OCR model is set up'));
    expect(screen.queryByRole('button', { name: 'Read with OCR' })).toBeNull();
  });

  it('shows chunks and the OCR label when OCR finds text', async () => {
    previewChunks
      .mockResolvedValueOnce(noText)
      .mockResolvedValue({ ...noText, no_text: false, used_ocr: true, total_chunks: 1, total_tokens: 3, chunks: [{ index: 0, text: 'scanned words', tokens: 3, char_start: 0, char_end: 13 }] });
    renderDialog();
    await userEvent.click(await screen.findByRole('button', { name: 'Read with OCR' }));
    expect(await screen.findByText('scanned words')).toBeInTheDocument();
    expect(screen.getByText(/read with OCR/)).toBeInTheDocument();
    expect(screen.getByTestId('preview-index')).toBeEnabled();
  });
});

describe('ChunkPreviewDialog damaged files in a mixed batch', () => {
  it('lists a file that failed before preview as a skipped row in plain words', async () => {
    previewChunks.mockResolvedValue({ ...noText, no_text: false, total_chunks: 1, total_tokens: 3, chunks: [{ index: 0, text: 'good words', tokens: 3, char_start: 0, char_end: 10 }] });
    render(
      <ChunkPreviewDialog
        open knowledgeSource="src" items={[{ id: 'ok', label: 'good.pdf', file: 'file-ok' }]}
        skipped={[{ id: 'bad', label: 'broken.pdf', reason: 'This PDF looks damaged or is not a real PDF, so we could not read it.' }]}
        onBack={() => {}} onCancel={() => {}} onIndex={() => {}}
      />,
    );
    const row = await screen.findByTestId('preview-skipped-bad');
    expect(row).toHaveTextContent('broken.pdf');
    expect(row).toHaveTextContent('damaged or is not a real PDF');
    expect(row).toHaveTextContent('will be skipped');
  });

  it('says a PDF that fails at preview time is damaged, not a raw error', () => {
    const failure = Object.assign(new Error('Could not preview this content'), { originalError: { exception: 'pypdf.errors.PdfReadError: EOF marker not found startxref' } });
    expect(previewErrorMessage(failure)).toBe('This PDF looks damaged or is not a real PDF. It will be skipped.');
    expect(previewErrorMessage(new Error('Server is busy'))).toBe('Server is busy');
  });
});
