// @vitest-environment jsdom
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

vi.mock('@/services/openapi/openApiImportApi', () => ({
  previewOpenApi: vi.fn(),
  commitOpenApi: vi.fn(),
  testOpenApiOperation: vi.fn(),
  listAuthProfiles: vi.fn().mockResolvedValue([]),
}));
vi.mock('sonner', () => ({ toast: { error: vi.fn(), success: vi.fn() } }));

import * as api from '@/services/openapi/openApiImportApi';
import { OpenApiImportDialog } from './OpenApiImportDialog';

const previewResult = {
  spec_hash: 'h1', spec_version: '1', title: 'Pets', servers: ['https://api.example.com'], warnings: [],
  operations: [
    { operation_id: 'listPets', method: 'GET', path: '/pets', tags: ['pets'], classification: 'read', reasons: [], unsupported: [] },
    { operation_id: 'deletePet', method: 'DELETE', path: '/pets/{id}', tags: ['pets'], classification: 'destructive', reasons: [], unsupported: [] },
  ],
} as const;

describe('OpenApiImportDialog', () => {
  beforeEach(() => vi.clearAllMocks());

  it('previews, leaves destructive ops unselected and commits only selected ids', async () => {
    const user = userEvent.setup();
    vi.mocked(api.previewOpenApi).mockResolvedValue(previewResult as never);
    vi.mocked(api.commitOpenApi).mockResolvedValue({ import: 'I1', status: 'Imported', spec_hash: 'h1', tools: [], skipped: [], warnings: [], breaking_changes: [] });
    const onImported = vi.fn();
    render(<OpenApiImportDialog open onOpenChange={() => {}} onImported={onImported} />);

    await user.type(screen.getByLabelText('Spec content'), '{{}');
    await user.click(screen.getByText('Preview'));
    await waitFor(() => expect(screen.getByLabelText('Select listPets')).toBeInTheDocument());
    expect(screen.getByLabelText('Select listPets')).toBeChecked();
    expect(screen.getByLabelText('Select deletePet')).not.toBeChecked();

    await user.click(screen.getByText(/Next \(1\)/));
    await user.click(screen.getByText('Import'));
    await waitFor(() => expect(api.commitOpenApi).toHaveBeenCalled());
    const args = vi.mocked(api.commitOpenApi).mock.calls[0][0];
    expect(args.selected_operation_ids).toEqual(['listPets']);
    expect(args.base_url).toBe('https://api.example.com');
    expect(args.expected_spec_hash).toBe('h1');
    expect(args.acknowledge_breaking).toBe(0);
    expect(onImported).toHaveBeenCalled();
  });

  it('does not report success when breaking changes block the update', async () => {
    const user = userEvent.setup();
    vi.mocked(api.previewOpenApi).mockResolvedValue(previewResult as never);
    vi.mocked(api.commitOpenApi).mockResolvedValue({
      import: 'I1', status: 'Update Pending', spec_hash: 'h1', tools: [], skipped: [], warnings: [],
      breaking_changes: [{ operation_id: 'listPets', message: 'removed param' }], affected: [{ tool: 't', agents: ['A1'] }],
    });
    const onImported = vi.fn();
    render(<OpenApiImportDialog open onOpenChange={() => {}} onImported={onImported} />);
    await user.type(screen.getByLabelText('Spec content'), '{{}');
    await user.click(screen.getByText('Preview'));
    await user.click(await screen.findByText(/Next \(1\)/));
    await user.click(screen.getByText('Import'));
    expect(await screen.findByText('Acknowledge and update')).toBeInTheDocument();
    expect(onImported).not.toHaveBeenCalled();
    await user.click(screen.getByText('Acknowledge and update'));
    expect(vi.mocked(api.commitOpenApi).mock.calls[1][0]).toMatchObject({ acknowledge_breaking: 1, import_name: 'I1' });
  });
});
