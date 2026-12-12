import { describe, expect, it } from 'vitest';
import { parseSchemaText, summarizeSchema } from './schemaUtils';

describe('parseSchemaText', () => {
  it('treats empty text as not set', () => {
    expect(parseSchemaText('  ', { requireObject: true })).toEqual({ ok: true, value: null });
  });
  it('rejects invalid JSON, non-objects, remote refs and a non-object top level', () => {
    expect(parseSchemaText('{', { requireObject: true })).toMatchObject({ ok: false });
    expect(parseSchemaText('[1]', { requireObject: false })).toMatchObject({ ok: false });
    expect(parseSchemaText('{"type":"object","properties":{"a":{"$ref":"http://x/y"}}}', { requireObject: true })).toMatchObject({ ok: false });
    expect(parseSchemaText('{"type":"string"}', { requireObject: true })).toMatchObject({ ok: false });
    expect(parseSchemaText('{"type":"string"}', { requireObject: false })).toMatchObject({ ok: true });
  });
});

describe('summarizeSchema', () => {
  it('summarizes fields and required count', () => {
    expect(summarizeSchema(null)).toBe('not set');
    expect(summarizeSchema('{"type":"object"}')).toBe('any object');
    expect(summarizeSchema('{"properties":{"a":{},"b":{}},"required":["a"]}')).toBe('2 fields (1 required)');
    expect(summarizeSchema('{"properties":{"a":{}}}')).toBe('1 field');
    expect(summarizeSchema('nope')).toBe('invalid');
  });
});
