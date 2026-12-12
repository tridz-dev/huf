import type { FlowEdge, FlowEdgeData, FlowEdgeRoute } from '@/types/flow.types';

/** Valid values of a handle id / edge route other than 'next'. */
export const FLOW_EDGE_ROUTES: readonly FlowEdgeRoute[] = [
    'next', 'error', 'true', 'false', 'option', 'default', 'approve', 'reject', 'timeout', 'body', 'fallback',
];

const ROUTE_LABELS: Partial<Record<FlowEdgeRoute, string>> = {
    error: 'On error', true: 'True', false: 'False', default: 'Default',
    approve: 'Approved', reject: 'Rejected', timeout: 'Timed out', body: 'Each item', fallback: "Can't tell",
};

/** Route of a canvas edge: `data.route`, else the source handle id, else 'next'. */
export function edgeRoute(edge: FlowEdge): FlowEdgeRoute {
    const fromData = (edge.data as { route?: FlowEdgeRoute } | undefined)?.route;
    if (fromData) return fromData;
    const handle = edge.sourceHandle as FlowEdgeRoute | null | undefined;
    if (handle && FLOW_EDGE_ROUTES.includes(handle)) return handle;
    return 'next';
}

/** Deterministic edge id. `index` disambiguates repeated routes (options, body heads, branches). */
export function makeFlowEdgeId(source: string, route: FlowEdgeRoute, target: string, index?: number): string {
    return `${source}:${route}${index === undefined ? '' : `#${index}`}->${target}`;
}

export interface MakeFlowEdgeOptions {
    /** router option label (route 'option'). */
    label?: string;
    /** position among same-route edges of the source (option/body). */
    index?: number;
    /** router.decision rule check (route 'option'). */
    expression?: string;
    /** split branch weight (route 'option'). */
    weight?: number;
}

/** Build the canonical canvas edge for a route. Used by deserialize; WP-D should use it for new connections. */
export function makeFlowEdge(source: string, target: string, route: FlowEdgeRoute, opts: MakeFlowEdgeOptions = {}): FlowEdge {
    const label = route === 'option' ? opts.label ?? target
        : ROUTE_LABELS[route];
    const data: FlowEdgeData = opts.expression !== undefined ? { route, expression: opts.expression } : { route };
    if (typeof opts.weight === 'number') data.weight = opts.weight;
    const edge: FlowEdge = {
        id: makeFlowEdgeId(source, route, target, route === 'option' || route === 'body' ? opts.index ?? 0 : undefined),
        source,
        target,
        type: 'default',
        data,
    };
    if (route !== 'next') edge.sourceHandle = route;
    if (label !== undefined) edge.label = label;
    return edge;
}
