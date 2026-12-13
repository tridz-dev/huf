import { describe, expect, it } from 'vitest';
import { hideUnterminatedArtifact, stripStyleBlocks } from './messageTextSafety';

describe('stripStyleBlocks', () => {
	it('removes a raw style block but keeps surrounding text', () => {
		expect(stripStyleBlocks('before <style>.a{color:red}</style> after')).toBe('before  after');
	});
	it('removes an unclosed style block to the end', () => {
		expect(stripStyleBlocks('hi <style>.a{color:red}')).toBe('hi ');
	});
	it('keeps style shown inside code', () => {
		const code = 'use `<style>x</style>` or\n```html\n<style>a{}</style>\n```';
		expect(stripStyleBlocks(code)).toBe(code);
	});
});

describe('hideUnterminatedArtifact', () => {
	it('drops an artifact without a closing tag', () => {
		const out = hideUnterminatedArtifact('Here you go\n<artifact type="code" title="x">\nprint(1)\nmore');
		expect(out).toEqual({ text: 'Here you go', incomplete: true });
	});
	it('leaves a complete artifact alone', () => {
		const text = 'a <artifact type="code">x</artifact> b';
		expect(hideUnterminatedArtifact(text)).toEqual({ text, incomplete: false });
	});
	it('drops only the unterminated one after a complete one', () => {
		const out = hideUnterminatedArtifact('<artifact type="code">x</artifact> mid <artifact type="html">y');
		expect(out.text).toBe('<artifact type="code">x</artifact> mid');
		expect(out.incomplete).toBe(true);
	});
	it('hides a half-typed opening tag at the end', () => {
		expect(hideUnterminatedArtifact('text <artif').text).toBe('text');
		expect(hideUnterminatedArtifact('a < b').text).toBe('a < b');
	});
	it('ignores artifact tags inside code', () => {
		const text = 'Use `<artifact type="code">` in a fence:\n```\n<artifact>\n```';
		expect(hideUnterminatedArtifact(text)).toEqual({ text, incomplete: false });
	});
});
