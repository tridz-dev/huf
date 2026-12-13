import { describe, expect, it } from 'vitest';
import { deriveFieldname, validateBuilder } from './fieldRules';

describe('reserved fieldnames', () => {
	it('suffixes names derived from a clashing label', () => {
		expect(deriveFieldname('Hook', new Set(), 'new_field')).toBe('hook_field');
		expect(deriveFieldname('Save', new Set(['save_field']), 'new_field')).toBe('save_field_2');
		expect(deriveFieldname('Status', new Set(), 'new_field')).toBe('status');
	});

	it('reports an explicit clashing fieldname', () => {
		const e = validateBuilder('T', [{ fieldname: 'hook', fieldtype: 'Data', label: 'Hook' }]);
		expect(e.fields[0].label).toContain('"hook" is reserved');
	});

	it('tells how to fix a clashing field that is already saved, and allows layout names', () => {
		const e = validateBuilder(
			'T',
			[
				{ fieldname: 'hook', fieldtype: 'Data', label: 'Renamed' },
				{ fieldname: 'meta', fieldtype: 'Section Break', label: 'Meta' },
			],
			{ hook: 'Data' },
		);
		expect(e.fields[0].label).toContain('Remove this field');
		expect(e.count).toBe(1);
	});
});
