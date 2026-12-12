/** Parsing for the Hub flow-builder `render` envelope: `{render: {kind, data}}`. Unknown kinds fall back to JSON. */
export const FLOW_RENDER_KINDS = ['flow_diff', 'flow_validation', 'flow_dry_run', 'flow_draft'] as const;
export type FlowRenderKind = (typeof FLOW_RENDER_KINDS)[number];

export interface FlowRenderEnvelope {
	kind: FlowRenderKind;
	data: Record<string, unknown>;
}

const isObj = (v: unknown): v is Record<string, unknown> => !!v && typeof v === 'object' && !Array.isArray(v);

const tryJson = (text: string): unknown => {
	try {
		return JSON.parse(text);
	} catch {
		return undefined;
	}
};

const TOOL_RESULT_MARKER = '**Tool Result:**';

/**
 * Tool results reach the chat in three shapes: a JSON string/object, the socket wrapper `{output: "<json>"}`
 * (used when the result was not already an object) and the persisted message text
 * `Requesting Tool: x ... **Tool Result:**\n<json>`. Unwrap to the underlying object, or return `raw` unchanged.
 */
export function peelToolResult(raw: unknown, depth = 0): unknown {
	if (depth > 3) return raw;
	if (isObj(raw)) {
		return typeof raw.output === 'string' && !('render' in raw) ? peelToolResult(raw.output, depth + 1) : raw;
	}
	if (typeof raw !== 'string') return raw;
	const text = raw.trim();
	const marker = text.indexOf(TOOL_RESULT_MARKER);
	const parsed = tryJson(marker >= 0 ? text.slice(marker + TOOL_RESULT_MARKER.length).trim() : text);
	return isObj(parsed) ? peelToolResult(parsed, depth + 1) : raw;
}

/** Text form of a tool result for text-based parsers (e.g. the approval request scanner). */
export function toolResultText(raw: unknown): string | null {
	const value = peelToolResult(raw);
	if (typeof value === 'string') return value;
	return isObj(value) ? JSON.stringify(value) : null;
}

/** Markers of a saved or forked draft result that carries no `render` envelope (older servers, or a copy). */
export const DRAFT_RESULT_MARKER = /"is_draft_copy"|"forked_from"|"validation_problems"/;

/** A bare draft result (fork, saved update or create) turned into the `flow_draft` card data, or null. */
function draftEnvelope(value: Record<string, unknown>): FlowRenderEnvelope | null {
	const flowId = typeof value.flow_id === 'string' ? value.flow_id : '';
	const isDraft = value.is_draft_copy === true || typeof value.forked_from === 'string' || Array.isArray(value.validation_problems);
	if (!flowId || !isDraft || value.ok === false || value.saved === false) return null;
	const { render: _render, ...data } = value;
	void _render;
	return { kind: 'flow_draft', data };
}

export function parseFlowRenderEnvelope(raw: unknown): FlowRenderEnvelope | null {
	if (typeof raw === 'string' && !raw.includes('render') && !DRAFT_RESULT_MARKER.test(raw)) return null;
	const value = peelToolResult(raw);
	if (!isObj(value)) return null;
	if (!isObj(value.render)) return draftEnvelope(value);
	const { kind, data } = value.render;
	if (!(FLOW_RENDER_KINDS as readonly unknown[]).includes(kind) || !isObj(data)) return null;
	return { kind: kind as FlowRenderKind, data };
}

/** Site-relative canvas path for the SPA router (its basename is `/huf`, so this is the router path). */
export function flowCanvasPath(flowId: string): string {
	return `/flows/${encodeURIComponent(flowId)}`;
}

export const asList = (v: unknown): Record<string, unknown>[] => (Array.isArray(v) ? v.filter(isObj) : []);
export const str = (v: unknown): string => (typeof v === 'string' ? v : v == null ? '' : String(v));
