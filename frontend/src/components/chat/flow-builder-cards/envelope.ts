/** Parsing for the Hub flow-builder `render` envelope: `{render: {kind, data}}`. Unknown kinds fall back to JSON. */
export const FLOW_RENDER_KINDS = ['flow_diff', 'flow_validation', 'flow_dry_run'] as const;
export type FlowRenderKind = (typeof FLOW_RENDER_KINDS)[number];

export interface FlowRenderEnvelope {
	kind: FlowRenderKind;
	data: Record<string, unknown>;
}

const isObj = (v: unknown): v is Record<string, unknown> => !!v && typeof v === 'object' && !Array.isArray(v);

export function parseFlowRenderEnvelope(raw: unknown): FlowRenderEnvelope | null {
	let value: unknown = raw;
	if (typeof raw === 'string') {
		if (!raw.includes('"render"')) return null;
		try {
			value = JSON.parse(raw);
		} catch {
			return null;
		}
	}
	if (!isObj(value) || !isObj(value.render)) return null;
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
