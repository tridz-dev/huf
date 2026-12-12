// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { DocumentMetadataEditor } from './DocumentMetadataEditor';
import { MetadataSchemaEditor } from './MetadataSchemaEditor';
import * as api from './metadataSchema';

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const field = (o: Partial<api.MetadataField>): api.MetadataField => ({ ...api.emptyField(), ...o });

describe('metadata schema helpers', () => {
  it('validates the draft', () => {
    expect(api.validateSchemaDraft([field({ fieldname: 'year' })])).toBeNull();
    expect(api.validateSchemaDraft([field({ fieldname: '1x' })])).toMatch(/not a valid/);
    expect(api.validateSchemaDraft([field({ fieldname: 'Page' })])).toMatch(/reserved/);
    expect(api.validateSchemaDraft([field({ fieldname: 'a' }), field({ fieldname: 'A' })])).toMatch(/twice/);
    expect(api.validateSchemaDraft([field({ fieldname: 'd', type: 'enum' })])).toMatch(/allowed value/);
  });

  it('parses allowed values and metadata text', () => {
    expect(api.parseAllowedValues('a\n b \n\na')).toEqual(['a', 'b']);
    expect(api.parseMetadataText('').value).toEqual({});
    expect(api.parseMetadataText('{oops').error).toMatch(/valid JSON/);
    expect(api.parseMetadataText('[1]').error).toMatch(/object/);
    expect(api.parseMetadataText('{"input_id": 1}').error).toMatch(/Reserved/);
    expect(api.parseMetadataText('{"year": 2024}').value).toEqual({ year: 2024 });
  });
});

describe('MetadataSchemaEditor', () => {
  beforeEach(() => vi.restoreAllMocks());

  const loaded = (fields: api.MetadataField[] = []) =>
    vi.spyOn(api, 'describeMetadataSchema').mockResolvedValue({ source: 's', enforce_schema: false, fields, sample_values: {} });

  it('hides editing controls without write access', async () => {
    loaded([field({ fieldname: 'year', type: 'number' })]);
    render(<MetadataSchemaEditor knowledgeSource="s" canWrite={false} />);
    await screen.findByTestId('metadata-field-row');
    expect(screen.queryByTestId('save-metadata-schema')).toBeNull();
    expect(screen.getByLabelText('Field name')).toHaveProperty('disabled', true);
  });

  it('blocks saving an invalid draft and saves a valid one', async () => {
    loaded();
    const save = vi.spyOn(api, 'saveMetadataSchema').mockResolvedValue({ source: 's', enforce_schema: true, fields: [], sample_values: {} });
    render(<MetadataSchemaEditor knowledgeSource="s" canWrite />);
    await screen.findByText(/No fields yet/);
    fireEvent.click(screen.getByText('Add field'));
    fireEvent.click(screen.getByTestId('save-metadata-schema'));
    expect(await screen.findByRole('alert')).toBeTruthy();
    expect(save).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText('Field name'), { target: { value: 'year' } });
    fireEvent.click(screen.getByTestId('save-metadata-schema'));
    await waitFor(() => expect(save).toHaveBeenCalledTimes(1));
    expect(save.mock.calls[0][1][0].fieldname).toBe('year');
  });
});

describe('DocumentMetadataEditor', () => {
  it('rejects reserved keys client-side and saves valid JSON', async () => {
    const set = vi.spyOn(api, 'setInputMetadata').mockResolvedValue({ name: 'x', metadata: {} });
    render(<DocumentMetadataEditor knowledgeInput="x" value={null} canWrite />);
    const box = screen.getByLabelText('Document metadata');
    fireEvent.change(box, { target: { value: '{"page": 1}' } });
    fireEvent.click(screen.getByText('Save metadata'));
    expect(await screen.findByRole('alert')).toBeTruthy();
    expect(set).not.toHaveBeenCalled();
    fireEvent.change(box, { target: { value: '{"year": 2024}' } });
    fireEvent.click(screen.getByText('Save metadata'));
    await waitFor(() => expect(set).toHaveBeenCalledWith('x', { year: 2024 }));
  });

  it('is read-only without write access', () => {
    render(<DocumentMetadataEditor knowledgeInput="x" value='{"a": 1}' canWrite={false} />);
    expect(screen.queryByText('Save metadata')).toBeNull();
    expect(screen.getByLabelText('Document metadata')).toHaveProperty('readOnly', true);
  });
});
