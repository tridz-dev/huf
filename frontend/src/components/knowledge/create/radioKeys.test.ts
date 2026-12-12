import { describe, expect, it } from 'vitest';
import { nextRadioIndex } from './radioKeys';

describe('nextRadioIndex', () => {
	it('Home and End jump to the ends', () => {
		expect(nextRadioIndex('Home', 2, 3)).toBe(0);
		expect(nextRadioIndex('End', 0, 3)).toBe(2);
	});
	it('arrows wrap', () => {
		expect(nextRadioIndex('ArrowRight', 2, 3)).toBe(0);
		expect(nextRadioIndex('ArrowLeft', 0, 3)).toBe(2);
	});
	it('ignores other keys', () => expect(nextRadioIndex('a', 0, 3)).toBeNull());
});
