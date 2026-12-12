import { describe, expect, it } from 'vitest';
import { decodeDataValue, parseUIComponents } from './uiComponentParser';

describe('decodeDataValue', () => {
	it('decodes each entity once', () => {
		expect(decodeDataValue('&amp;lt;')).toBe('&lt;');
		expect(decodeDataValue('&amp;amp;')).toBe('&amp;');
		expect(decodeDataValue('&amp;quot;')).toBe('&quot;');
		expect(decodeDataValue('&amp;#39;')).toBe('&#39;');
	});
	it('decodes plain entities', () => {
		expect(decodeDataValue('&lt;b&gt; &quot;x&quot; &#39;y&#39; &amp;')).toBe('<b> "x" \'y\' &');
	});
});

describe('parseUIComponents', () => {
	it('keeps a double-encoded entity as literal text', () => {
		const r = parseUIComponents(
			`<ui-component type="stats-card" data='{"title":"a &amp;lt; b"}' />`,
		);
		expect(r.components[0].data).toEqual({ title: 'a &lt; b' });
	});
	it('flags invalid JSON', () => {
		const r = parseUIComponents(`<ui-component type="x" data='nope' />`);
		expect(r.components[0].error).toBeTruthy();
	});
});
