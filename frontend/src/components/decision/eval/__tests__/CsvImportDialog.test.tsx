// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({ importCases: vi.fn() }));
vi.mock('@/services/decision/decisionEvalApi', () => api);
vi.mock('sonner', () => ({ toast: { success: vi.fn(), warning: vi.fn(), error: vi.fn() } }));

import { CsvImportDialog, previewCsv } from '../CsvImportDialog';

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

const CSV = 'state.text,expected.route\nhello,billing\n"two\nlines",sales\nbye,sales\n';

describe('previewCsv', () => {
  it('handles quoted newlines, BOM and CRLF', () => {
    const out = previewCsv('﻿a,b\r\n"x\ny",2\r\n3,4\r\n', 5);
    expect(out.header).toEqual(['a', 'b']);
    expect(out.total).toBe(2);
    expect(out.rows[0]).toEqual(['x\ny', '2']);
  });
});

describe('CsvImportDialog', () => {
  it('previews pasted CSV and lists row errors after import', async () => {
    api.importCases.mockResolvedValue({
      imported: 2,
      case_count: 5,
      errors: [{ row: 2, column: 'expected.route', message: 'Unknown question' }],
    });
    const onImported = vi.fn();
    render(<CsvImportDialog open onOpenChange={() => {}} evalSet="EVS-1" questions={{ route: 'select' }} onImported={onImported} />);
    fireEvent.change(screen.getByLabelText('CSV'), { target: { value: CSV } });
    expect(screen.getByTestId('csv-preview').textContent).toContain('3');
    expect(screen.getByTestId('csv-preview').textContent).toContain('hello');
    fireEvent.click(screen.getByText('Import'));
    await waitFor(() => expect(screen.getByTestId('csv-errors')).toBeTruthy());
    expect(api.importCases).toHaveBeenCalledWith('EVS-1', CSV, 'append');
    expect(screen.getByTestId('csv-errors').textContent).toContain('Unknown question');
    expect(onImported).toHaveBeenCalled();
  });

  it('shows the template header and sample row on separate lines', () => {
    render(<CsvImportDialog open onOpenChange={() => {}} evalSet="EVS-1" questions={{ route: 'select' }} onImported={() => {}} />);
    const box = screen.getByLabelText('Template header and sample row') as HTMLTextAreaElement;
    const lines = box.value.trim().split('\n');
    expect(lines).toHaveLength(2);
    expect(lines[0]).toContain('state.text');
  });

  it('keeps Import disabled until there is text', () => {
    render(<CsvImportDialog open onOpenChange={() => {}} evalSet="EVS-1" questions={{}} onImported={() => {}} />);
    expect((screen.getByText('Import') as HTMLButtonElement).disabled).toBe(true);
  });
});
