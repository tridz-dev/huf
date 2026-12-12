import { useEffect, useRef, useState, type ReactNode } from 'react';
import { cn } from '@/lib/utils';

/** Tallest an artifact preview/source grows inline before it scrolls (rem, not px). */
export const ARTIFACT_MAX_HEIGHT_REM = 30;

/** Frame heights are kept within these bounds (px) so one reply cannot take over the transcript. */
export const FRAME_MIN_HEIGHT = 80;
export const FRAME_MAX_HEIGHT = 640;

export function clampFrameHeight(height: number, min = FRAME_MIN_HEIGHT, max = FRAME_MAX_HEIGHT): number {
	if (!Number.isFinite(height)) return min;
	return Math.min(max, Math.max(min, Math.ceil(height)));
}

/**
 * Caps tall content at a fixed height with an expand control. The scroll area is
 * keyboard-focusable and labelled; `unbounded` (fullscreen) removes the cap.
 */
export function BoundedBlock({
	children,
	label,
	unbounded = false,
	className,
}: {
	children: ReactNode;
	label: string;
	unbounded?: boolean;
	className?: string;
}) {
	const ref = useRef<HTMLDivElement>(null);
	const [expanded, setExpanded] = useState(false);
	const [overflowing, setOverflowing] = useState(false);

	useEffect(() => {
		const el = ref.current;
		if (!el) return;
		const measure = () => setOverflowing(el.scrollHeight > el.clientHeight + 1 || expanded);
		measure();
		if (typeof ResizeObserver === 'undefined') return;
		const observer = new ResizeObserver(measure);
		observer.observe(el);
		if (el.firstElementChild) observer.observe(el.firstElementChild);
		return () => observer.disconnect();
	}, [expanded, children]);

	const capped = !unbounded && !expanded;
	return (
		<div className={cn('flex flex-col gap-1', className)}>
			<div
				ref={ref}
				role="region"
				aria-label={label}
				tabIndex={0}
				style={capped ? { maxHeight: `${ARTIFACT_MAX_HEIGHT_REM}rem` } : undefined}
				className={cn('overflow-auto focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring', capped && 'rounded')}
			>
				{children}
			</div>
			{!unbounded && overflowing && (
				<button
					type="button"
					onClick={() => setExpanded((v) => !v)}
					aria-expanded={expanded}
					className="self-start text-micro text-steel underline underline-offset-2 hover:text-ink"
				>
					{expanded ? 'Show less' : 'Show all'}
				</button>
			)}
		</div>
	);
}

/**
 * Sandboxed preview whose height follows its content. Scripts stay disabled
 * (no `allow-scripts`), so same-origin access only lets the page read the height.
 */
export function AutoHeightFrame({ srcDoc, title, className }: { srcDoc: string; title: string; className?: string }) {
	const ref = useRef<HTMLIFrameElement>(null);
	const [height, setHeight] = useState<number>(FRAME_MIN_HEIGHT * 2);
	// Dynamic geometry is applied to the element directly (no inline style prop).
	useEffect(() => {
		if (ref.current) ref.current.style.height = `${height}px`;
	}, [height]);

	const measure = () => {
		const doc = ref.current?.contentDocument;
		if (!doc) return;
		const h = Math.max(doc.documentElement?.scrollHeight ?? 0, doc.body?.scrollHeight ?? 0);
		if (h > 0) setHeight(clampFrameHeight(h));
	};

	return (
		<iframe
			ref={ref}
			srcDoc={srcDoc}
			sandbox="allow-same-origin"
			title={title}
			onLoad={measure}
			className={cn('w-full rounded border bg-panel', className)}
		/>
	);
}
