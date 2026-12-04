// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { TooltipProvider } from "@/components/ui/tooltip";
import { file as frappeFile } from '@/lib/frappe-sdk';
import { getImportOptions, startImport } from '@/services/knowledgeApi';
import { AddContentDialog } from './AddContentDialog';

vi.mock('@/lib/frappe-sdk', () => ({ file: { uploadFile: vi.fn() } }));
vi.mock('@/services/knowledgeApi', () => ({ getImportOptions: vi.fn(), startImport: vi.fn() }));
vi.mock('./chunkPreview/ChunkPreviewDialog', () => ({
  ChunkPreviewDialog: ({ open, onIndex }: { open: boolean; onIndex: (settings: null) => void }) =>
    open ? <button onClick={() => onIndex(null)}>Index previewed file</button> : null,
}));

describe('Knowledge upload identity', () => {
  beforeEach(() => {
    vi.resetAllMocks();
    vi.mocked(getImportOptions).mockResolvedValue({
      source_kinds: ['Upload', 'Zip'],
      allowed_extensions: ['txt'],
    } as Awaited<ReturnType<typeof getImportOptions>>);
    vi.mocked(frappeFile.uploadFile).mockResolvedValue({
      data: { message: { name: 'FILE-1', file_name: 'notes77ab12.txt' } },
    } as Awaited<ReturnType<typeof frappeFile.uploadFile>>);
    vi.mocked(startImport).mockResolvedValue({ ingestion: 'ING-1', status: 'Scanning', source_kind: 'Upload' });
  });
  afterEach(cleanup);

  it('submits the client filename using the File already uploaded for preview', async () => {
    render(<TooltipProvider><AddContentDialog open onOpenChange={vi.fn()} knowledgeSource="KS-1"
      initialFiles={[new File(['changed'], 'notes.txt')]} onStarted={vi.fn()} /></TooltipProvider>);
    fireEvent.click(await screen.findByTestId('preview-chunks'));
    fireEvent.click(await screen.findByRole('button', { name: 'Index previewed file' }));
    await waitFor(() => expect(startImport).toHaveBeenCalledWith('KS-1', 'Upload', {
      files: [{ file: 'FILE-1', client_filename: 'notes.txt' }],
    }));
    expect(frappeFile.uploadFile).toHaveBeenCalledTimes(1);
  });

  it('keeps the single archive request as a Zip File reference', async () => {
    render(<TooltipProvider><AddContentDialog open onOpenChange={vi.fn()} knowledgeSource="KS-1"
      initialFiles={[new File(['archive'], 'notes.zip')]} onStarted={vi.fn()} /></TooltipProvider>);
    const submit = screen.getByTestId('import-submit');
    await waitFor(() => expect((submit as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(submit);
    await waitFor(() => expect(startImport).toHaveBeenCalledWith('KS-1', 'Zip', { file: 'FILE-1' }));
  });
});
