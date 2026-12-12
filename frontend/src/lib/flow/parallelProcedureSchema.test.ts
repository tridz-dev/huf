import { describe, expect, it } from 'vitest';
import schema from '../../../../huf/ai/graph/graph_ir.schema.json';

describe('graph schema: parallel node max_concurrency', () => {
  it('says Procedure parallel nodes run in order with no speed-up and the field is reserved', () => {
    const text = JSON.stringify(schema);
    expect(text).toContain('Procedure profile: reserved, no effect today');
    expect(text).toContain('one after another, in order, with no speed-up');
  });
});
