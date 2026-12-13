/**
 * Display-only clean-up of assistant text before it is rendered as markdown.
 * Code spans and fences are never touched.
 */

const CODE_SEGMENT = /(```[\s\S]*?(?:```|$)|`[^`\n]*`)/;

/** Applies `fn` to the prose between code spans/fences and keeps the code verbatim. */
function mapProse(text: string, fn: (prose: string) => string): string {
	return text
		.split(CODE_SEGMENT)
		.map((part, i) => (i % 2 === 1 ? part : fn(part)))
		.join('');
}

const STYLE_BLOCK = /<style\b[^>]*>[\s\S]*?(?:<\/style>|$)/gi;

/** A raw `<style>` block must not show its CSS as visible text. */
export function stripStyleBlocks(text: string): string {
	if (!/<style\b/i.test(text)) return text;
	return mapProse(text, (prose) => prose.replace(STYLE_BLOCK, ''));
}

export interface UnterminatedArtifact {
	text: string;
	/** True when an opening `<artifact ...>` had no closing tag, so its body was dropped. */
	incomplete: boolean;
}

/**
 * An `<artifact>` whose closing tag has not arrived (still streaming, or
 * malformed) must not print its body as prose: everything from the opening
 * tag on is dropped, including a half-typed tag at the very end.
 */
export function hideUnterminatedArtifact(text: string): UnterminatedArtifact {
	let offset = 0;
	let cut = -1;
	const parts = text.split(CODE_SEGMENT);
	for (let i = 0; i < parts.length && cut < 0; i++) {
		const part = parts[i];
		if (i % 2 === 0) {
			const open = findOpenArtifact(part);
			if (open >= 0) cut = offset + open;
		}
		offset += part.length;
	}
	if (cut >= 0) {
		return { text: text.slice(0, cut).trimEnd(), incomplete: true };
	}
	// A partial opening tag at the very end ("<arti") is still being typed.
	const partial = /<(?:a(?:r(?:t(?:i(?:f(?:a(?:c(?:t)?)?)?)?)?)?)?)?$/i.exec(text);
	if (partial && partial[0].length > 1) return { text: text.slice(0, partial.index).trimEnd(), incomplete: false };
	return { text, incomplete: false };
}

/** Index of the first `<artifact ...>` in `prose` that has no `</artifact>` after it, else -1. */
function findOpenArtifact(prose: string): number {
	const opener = /<artifact(?:\s[^>]*)?>|<artifact\b[^>]*$/gi;
	let match: RegExpExecArray | null;
	let closedUpTo = 0;
	while ((match = opener.exec(prose)) !== null) {
		const close = prose.toLowerCase().indexOf('</artifact>', match.index + match[0].length);
		if (close < 0) return match.index;
		closedUpTo = close + '</artifact>'.length;
		opener.lastIndex = closedUpTo;
	}
	return -1;
}
