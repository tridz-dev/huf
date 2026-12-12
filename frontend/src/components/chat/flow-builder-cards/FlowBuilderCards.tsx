import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { ToolConfirmationCard } from '../confirmation/ToolConfirmationCard';
import { parseConfirmationRequest, type ToolConfirmation } from '@/services/toolConfirmation/toolConfirmationApi';
import { applyResolution, type ConfirmationResolution } from '../confirmation/confirmationResult';
import { asList, flowCanvasPath, parseFlowRenderEnvelope, str, toolResultText, type FlowRenderEnvelope } from './envelope';

type Data = Record<string, unknown>;

function Shell({ label, title, flowId, children }: { label: string; title: string; flowId?: string; children: ReactNode }) {
	return (
		<section aria-label={label} className="w-full max-w-chat-measure rounded-lg border bg-card p-3 text-ui-text">
			<header className="mb-2 flex items-center justify-between gap-2">
				<h4 className="font-medium">{title}</h4>
				{flowId ? (
					<Link to={flowCanvasPath(flowId)} className="text-xs text-primary underline" aria-label={`Open flow ${flowId} in canvas`}>
						Open in canvas
					</Link>
				) : null}
			</header>
			{children}
		</section>
	);
}

function Group({ title, items }: { title: string; items: string[] }) {
	if (!items.length) return null;
	return (
		<div className="mb-1">
			<div className="text-xs font-medium text-muted-foreground">{title} ({items.length})</div>
			<ul className="list-disc pl-5">{items.map((t, i) => <li key={i}>{t}</li>)}</ul>
		</div>
	);
}

const node = (n: Data) => str(n.label || n.id) + (n.type ? ` (${str(n.type)})` : '');
const edge = (e: Data) => `${str(e.source ?? e.from)} → ${str(e.target ?? e.to)}`;

function CopyNote({ message }: { message: unknown }) {
	const text = str(message);
	return text ? <p role="note" className="mb-2 text-xs text-muted-foreground">{text}</p> : null;
}

function changedStep(c: Data): string {
	const id = str(c.id);
	if (c.layout_only === true) return `${id}: moved on the canvas (layout only)`;
	const details = asList(c.details);
	if (!details.length) return id + (Array.isArray(c.fields) ? `: ${c.fields.join(', ')}` : '');
	const line = (d: Data) => {
		const key = str(d.path).replace(/^config\./, '');
		return d.hidden === true ? `${key} changed` : `${key}: ${str(d.before)} -> ${str(d.after)}`;
	};
	return `${id}: ${details.map(line).join('; ')}`;
}

export function FlowDiffCard({ data }: { data: Data }) {
	const diff = (data.diff && typeof data.diff === 'object' ? data.diff : data) as Data;
	const flowId = str(data.flow_id);
	const edges = (diff.edges ?? {}) as Data;
	const empty = diff.identical === true;
	return (
		<Shell label="Flow changes" title="Flow changes" flowId={flowId}>
			<CopyNote message={data.user_message} />
			{empty ? <p className="text-muted-foreground">No changes.</p> : null}
			<Group title="Steps added" items={asList(diff.added).map(node)} />
			<Group title="Steps removed" items={asList(diff.removed).map(node)} />
			<Group title="Steps changed" items={asList(diff.changed).map(changedStep)} />
			<Group title="Connections added" items={asList(edges.added).map(edge)} />
			<Group title="Connections removed" items={asList(edges.removed).map(edge)} />
		</Shell>
	);
}

export function FlowValidationCard({ data }: { data: Data }) {
	const report = (data.validation && typeof data.validation === 'object' ? data.validation : data) as Data;
	const ok = report.ok === true;
	const row = (r: Data) => [str(r.node_id), str(r.message || r.code)].filter(Boolean).join(': ');
	return (
		<Shell label="Flow validation" title={ok ? 'Validation passed' : 'Validation found problems'} flowId={str(data.flow_id)}>
			<p role="status" className={ok ? 'text-green-600' : 'text-destructive'}>{ok ? 'Ready.' : 'Fix these before publishing.'}</p>
			<Group title="Errors" items={asList(report.errors).map(row)} />
			<Group title="Unfinished" items={asList(report.issues).map(row)} />
			<Group title="Permissions" items={asList(report.permission_gaps).map(row)} />
			<Group title="Warnings" items={asList(report.warnings).map(row)} />
		</Shell>
	);
}

/** A saved or forked draft: copy notice, what is still unfinished (each with its fix) and a link to the canvas. */
export function FlowDraftCard({ data }: { data: Data }) {
	const problems = asList(data.validation_problems);
	const copy = data.is_draft_copy === true;
	const title = copy ? `Draft copy: ${str(data.flow_name || data.flow_id)}` : `Draft saved: ${str(data.flow_name || data.flow_id)}`;
	return (
		<Shell label="Flow draft" title={title} flowId={str(data.flow_id)}>
			<CopyNote message={data.user_message} />
			{data.publishable === true ? <p role="status" className="text-green-600">Ready to publish.</p> : null}
			<Group title="To finish" items={problems.map((p) => [str(p.node_id), str(p.message), str(p.fix) ? `Fix: ${str(p.fix)}` : ''].filter(Boolean).join(' - '))} />
		</Shell>
	);
}

export function FlowDryRunCard({ data }: { data: Data }) {
	const trace = asList(data.trace ?? data.steps);
	const status = str(data.status || (data.ok === false ? 'failed' : 'ok'));
	return (
		<Shell label="Flow test run" title={`Test run: ${status}`} flowId={str(data.flow_id)}>
			{data.message ? <p>{str(data.message)}</p> : null}
			<Group title="Steps" items={trace.map((s) => `${str(s.label || s.node_id || s.id)}: ${str(s.status)}`)} />
			<Group title="Problems" items={asList(data.errors).map((r) => str(r.message || r.code))} />
		</Shell>
	);
}

export interface FlowBuilderCardProps {
	envelope: FlowRenderEnvelope;
	/** Optional pending approval for the publish step (decided server-side through the existing endpoint). */
	confirmation?: ToolConfirmation | null;
	onUpdated?: (c: ToolConfirmation) => void;
	onDecided?: (c: ToolConfirmation) => void | Promise<void>;
}

export function FlowBuilderCard({ envelope, confirmation, onUpdated, onDecided }: FlowBuilderCardProps) {
	const { kind, data } = envelope;
	return (
		<div className="flex w-full flex-col gap-2">
			{kind === 'flow_diff' ? <FlowDiffCard data={data} /> : null}
			{kind === 'flow_diff' && data.validation && typeof data.validation === 'object' ? <FlowValidationCard data={data} /> : null}
			{kind === 'flow_draft' ? <FlowDraftCard data={data} /> : null}
			{kind === 'flow_validation' ? <FlowValidationCard data={data} /> : null}
			{kind === 'flow_dry_run' ? <FlowDryRunCard data={data} /> : null}
			{confirmation ? <ToolConfirmationCard confirmation={confirmation} onUpdated={onUpdated} onDecided={onDecided} /> : null}
		</div>
	);
}

export interface ToolCardOptions {
	/** Latest known state per approval id (a decided request must not render as pending again). */
	confirmationOverrides?: Record<string, ToolConfirmation>;
	/** Recorded outcomes (persisted `confirmation_result`) per approval id: a request with one renders resolved. */
	resolutions?: Record<string, ConfirmationResolution>;
	onUpdated?: (c: ToolConfirmation) => void;
	onDecided?: (c: ToolConfirmation) => void | Promise<void>;
}

const confirmationOf = (
	raw: unknown,
	overrides?: Record<string, ToolConfirmation>,
	resolutions?: Record<string, ConfirmationResolution>,
): ToolConfirmation | null => {
	const text = toolResultText(raw);
	const parsed = text ? parseConfirmationRequest(text) : null;
	return parsed ? applyResolution(overrides?.[parsed.id] ?? parsed, resolutions?.[parsed.id]) : null;
};

/** Returns the flow-builder card for a tool-result payload, or null so the caller keeps its generic rendering. */
export function renderFlowBuilderResult(raw: unknown, options: ToolCardOptions = {}): ReactNode | null {
	const envelope = parseFlowRenderEnvelope(raw);
	if (!envelope) return null;
	return (
		<FlowBuilderCard
			envelope={envelope}
			confirmation={confirmationOf(raw, options.confirmationOverrides, options.resolutions)}
			onUpdated={options.onUpdated}
			onDecided={options.onDecided}
		/>
	);
}

/** Flow-builder card for a result, or the approval card when the result is a bare approval request. */
export function renderToolResultCard(raw: unknown, options: ToolCardOptions = {}): ReactNode | null {
	const flow = renderFlowBuilderResult(raw, options);
	if (flow) return flow;
	const confirmation = confirmationOf(raw, options.confirmationOverrides, options.resolutions);
	if (!confirmation) return null;
	return (
		<div className="flex w-full flex-col">
			<ToolConfirmationCard confirmation={confirmation} onUpdated={options.onUpdated} onDecided={options.onDecided} />
		</div>
	);
}
