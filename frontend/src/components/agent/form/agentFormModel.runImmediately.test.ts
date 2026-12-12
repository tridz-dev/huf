// @vitest-environment jsdom
import { describe, expect, it } from 'vitest';
import { DEFAULT_FORM_VALUES, SECTION_FIELDS, formValuesToDoc, mapAgentDocToFormValues, tabForField } from './agentFormModel';

describe('run_immediately form mapping', () => {
  it.each([[1, true], [0, false], [undefined, false], [null, false]])('doc %j maps to form %j', (raw, expected) => {
    expect(mapAgentDocToFormValues({ run_immediately: raw } as never).run_immediately).toBe(expected);
  });
  it('maps true/false back to 1/0', () => {
    expect(formValuesToDoc({ ...DEFAULT_FORM_VALUES, run_immediately: true }).run_immediately).toBe(1);
    expect(formValuesToDoc({ ...DEFAULT_FORM_VALUES, run_immediately: false }).run_immediately).toBe(0);
    expect(formValuesToDoc({ ...DEFAULT_FORM_VALUES, run_immediately: undefined }).run_immediately).toBe(0);
  });
  it('new-agent defaults to on', () => {
    expect(DEFAULT_FORM_VALUES.run_immediately).toBe(true);
  });
  it('is owned by exactly one section (general) so autosave sends it once', () => {
    const owners = Object.entries(SECTION_FIELDS).filter(([, f]) => (f as readonly string[]).includes('run_immediately')).map(([k]) => k);
    expect(owners).toEqual(['general']);
  });
  it('tabForField routes it to the Advanced tab where the control lives', () => {
    expect(tabForField('run_immediately')).toBe('advanced');
  });
  it('round-trips through doc and back', () => {
    for (const v of [true, false]) {
      const doc = formValuesToDoc({ ...DEFAULT_FORM_VALUES, run_immediately: v });
      expect(mapAgentDocToFormValues(doc as never).run_immediately).toBe(v);
    }
  });
});
