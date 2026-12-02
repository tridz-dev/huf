import { describe, expect, it } from 'vitest';
import type { OpenApiOperation } from '@/services/openapi/openApiImportApi';
import {
  defaultSelection,
  filterOperations,
  groupByTag,
  overridesFor,
  setOverride,
  toggleSelection,
} from './openApiImport.utils';

const op = (id: string, extra: Partial<OpenApiOperation> = {}): OpenApiOperation => ({
  operation_id: id,
  method: 'GET',
  path: `/${id}`,
  tags: [],
  classification: 'read',
  reasons: [],
  unsupported: [],
  ...extra,
});

const ops = [
  op('listPets', { tags: ['pets'] }),
  op('createPet', { method: 'POST', tags: ['pets'], classification: 'write' }),
  op('deletePet', { method: 'DELETE', tags: ['pets'], classification: 'destructive' }),
  op('weird', { unsupported: ['cookie parameter x'] }),
  op('ping'),
];

describe('openApiImport.utils', () => {
  it('leaves destructive and unsupported operations unselected by default', () => {
    expect([...defaultSelection(ops)].sort()).toEqual(['createPet', 'listPets', 'ping']);
  });

  it('honours overrides when computing defaults', () => {
    expect(defaultSelection(ops, { listPets: 'destructive' }).has('listPets')).toBe(false);
    expect(defaultSelection(ops, { deletePet: 'write' }).has('deletePet')).toBe(true);
  });

  it('never selects an unsupported operation', () => {
    expect(toggleSelection(new Set(), ops[3], true).size).toBe(0);
    expect(toggleSelection(new Set(['a']), ops[0], true).has('listPets')).toBe(true);
    expect(toggleSelection(new Set(['listPets']), ops[0], false).size).toBe(0);
  });

  it('filters by id, path, method, summary and tag', () => {
    expect(filterOperations(ops, 'DELETE').map((o) => o.operation_id)).toEqual(['deletePet']);
    expect(filterOperations(ops, '  ').length).toBe(ops.length);
    expect(filterOperations(ops, 'nomatch')).toEqual([]);
  });

  it('groups by first tag with untagged last', () => {
    const groups = groupByTag(ops);
    expect(groups.map(([t]) => t)).toEqual(['pets', 'untagged']);
    expect(groups[1][1].map((o) => o.operation_id)).toEqual(['weird', 'ping']);
  });

  it('drops an override that matches the server classification', () => {
    const o = setOverride({}, ops[1], 'read');
    expect(o).toEqual({ createPet: 'read' });
    expect(setOverride(o, ops[1], 'write')).toEqual({});
  });

  it('sends overrides only for selected operations', () => {
    expect(overridesFor({ a: 'read', b: 'write' }, new Set(['b']))).toEqual({ b: 'write' });
  });
});
