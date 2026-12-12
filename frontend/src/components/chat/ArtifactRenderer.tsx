/**
 * Renderer component for AI-generated artifacts.
 *
 * This component takes a parsed artifact and renders it using the appropriate
 * visualization based on its type (code, html, svg, mermaid, etc.)
 */

import { useState, useCallback, useEffect } from 'react';
import {
	Artifact,
	ArtifactHeader,
	ArtifactTitle,
	ArtifactDescription,
	ArtifactActions,
	ArtifactAction,
	ArtifactContent,
	ArtifactClose,
} from '@/components/ai-elements/artifact';
import { CodeBlock } from '@/components/ai-elements/code-block';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import {
	CopyIcon,
	DownloadIcon,
	MaximizeIcon,
	MinimizeIcon,
	CheckIcon,
	CodeIcon,
	FileTextIcon,
	ImageIcon,
	LayoutIcon,
	BarChartIcon,
	ExternalLinkIcon,
	VideoIcon,
} from 'lucide-react';
import type { ParsedArtifact, ArtifactType } from '@/types/artifact.types';
import type { ParsedMessageContent } from '@/utils/messageContentParser';
import { writePreviewCache } from '@/utils/previewCache';
import { cn } from '@/lib/utils';
import { Mermaid } from '@/components/ui/mermaid';
import { AutoHeightFrame, BoundedBlock } from './BoundedBlock';
import { JSXPreview, JSXPreviewContent, JSXPreviewExport } from '@/components/ui/jsx-preview';
import { Video } from '@/components/ai-elements/video';
import { DocumentPreview } from '@/components/chat/DocumentPreview';
import { FrappeListView } from '@/components/chat/frappe-views/FrappeListView';
import { FrappeFormView } from '@/components/chat/frappe-views/FrappeFormView';
import { FrappeReportView } from '@/components/chat/frappe-views/FrappeReportView';
import type { FrappeViewPayload } from '@/types/artifact.types';
import { TableIcon } from 'lucide-react';
import { copyText } from '@/lib/clipboard';

/** Ids minted by the client-side parser for transient, unsaved artifacts. */
const TRANSIENT_ARTIFACT_ID = /^artifact-\d+-\d+$/;

/**
 * True when an id refers to a durable, server-owned Artifact row rather than a
 * throwaway id created while parsing message content in the browser. Only
 * durable artifacts can be fetched by name from the server.
 */
function isDurableArtifactId(id: string | undefined): id is string {
	return Boolean(id) && !TRANSIENT_ARTIFACT_ID.test(id as string);
}

interface ArtifactRendererProps {
	artifact: ParsedArtifact;
	onClose?: () => void;
	className?: string;
	/** Agent Message document name — enables "Open" for jsx/chart artifacts */
	messageId?: string;
	/** Parsed message content for same-session full-screen preview */
	previewContent?: ParsedMessageContent;
}

// Map artifact types to icons
const ARTIFACT_ICONS: Record<ArtifactType, typeof CodeIcon> = {
	code: CodeIcon,
	document: FileTextIcon,
	html: LayoutIcon,
	svg: ImageIcon,
	mermaid: LayoutIcon,
	'react-component': CodeIcon,
	markdown: FileTextIcon,
	jsx: LayoutIcon,
	chart: BarChartIcon,
	video: VideoIcon,
	'frappe-list': TableIcon,
	'frappe-form': FileTextIcon,
	'frappe-report': TableIcon,
};

// Map common language aliases to Shiki language names
const LANGUAGE_MAP: Record<string, string> = {
	js: 'javascript',
	ts: 'typescript',
	py: 'python',
	rb: 'ruby',
	yml: 'yaml',
	sh: 'bash',
	shell: 'bash',
	zsh: 'bash',
	dockerfile: 'docker',
	md: 'markdown',
	txt: 'text',
	text: 'text',
};

function normalizeLanguage(language?: string): string {
	if (!language) return 'text';
	const lower = language.toLowerCase();
	return LANGUAGE_MAP[lower] || lower;
}

/**
 * Parses a frappe-list/frappe-form/frappe-report artifact body (JSON per
 * FrappeViewPayload, emitted by
 * huf/ai/tools/frappe_generic.py::handle_render_frappe_view) and renders the
 * matching view component. Malformed JSON (or a payload missing the fields
 * these views need) falls back to a plain error message rather than
 * throwing, since this runs inside a streaming chat message.
 */
function renderFrappeView(type: 'frappe-list' | 'frappe-form' | 'frappe-report', content: string) {
	let payload: FrappeViewPayload;
	try {
		payload = JSON.parse(content) as FrappeViewPayload;
	} catch (error) {
		console.error('Failed to parse frappe view artifact payload:', error);
		return (
			<div className="text-sm text-destructive p-4">
				Could not parse this Frappe view - invalid JSON.
			</div>
		);
	}

	// Defensive normalization: a model asked to relay the tool's artifact tag
	// "verbatim" can still occasionally paraphrase a key name (observed:
	// gemini-3.6-flash emitting `doc` instead of `data` for mode="form"
	// while otherwise reproducing the payload faithfully). Recover the
	// common single-key-rename case rather than showing a hard error for
	// data that's actually all there.
	if (payload && payload.data === undefined && (payload as unknown as Record<string, unknown>).doc !== undefined) {
		payload = { ...payload, data: (payload as unknown as Record<string, unknown>).doc } as FrappeViewPayload;
	}

	if (!payload || !payload.meta || payload.data === undefined) {
		return (
			<div className="text-sm text-destructive p-4">
				This Frappe view is missing required data (meta/data).
			</div>
		);
	}

	switch (type) {
		case 'frappe-list':
			return <FrappeListView payload={payload} />;
		case 'frappe-form':
			return <FrappeFormView payload={payload} />;
		case 'frappe-report':
			return <FrappeReportView payload={payload} />;
	}
}

type ArtifactView = 'preview' | 'source';

export function ArtifactRenderer({
	artifact,
	onClose,
	className,
	messageId,
	previewContent,
}: ArtifactRendererProps) {
	const [isFullscreen, setIsFullscreen] = useState(false);
	const [isCopied, setIsCopied] = useState(false);
	const [view, setView] = useState<ArtifactView>('preview');

	const handleCopy = useCallback(async () => {
		try {
			if (!(await copyText(artifact.content))) throw new Error('Copy failed');
			setIsCopied(true);
			setTimeout(() => setIsCopied(false), 2000);
		} catch (error) {
			console.error('Failed to copy:', error);
		}
	}, [artifact.content]);

	const handleDownload = useCallback(() => {
		const blob = new Blob([artifact.content], { type: 'text/plain' });
		const url = URL.createObjectURL(blob);
		const a = document.createElement('a');
		a.href = url;

		// Determine file extension based on type and language
		let extension = 'txt';
		if (artifact.type === 'code' && artifact.language) {
			const langMap: Record<string, string> = {
				javascript: 'js',
				typescript: 'ts',
				python: 'py',
				ruby: 'rb',
				rust: 'rs',
				golang: 'go',
				go: 'go',
				java: 'java',
				csharp: 'cs',
				cpp: 'cpp',
				c: 'c',
				html: 'html',
				css: 'css',
				json: 'json',
				yaml: 'yml',
				markdown: 'md',
				sql: 'sql',
				bash: 'sh',
				shell: 'sh',
			};
			extension = langMap[artifact.language.toLowerCase()] || artifact.language;
		} else if (artifact.type === 'html') {
			extension = 'html';
		} else if (artifact.type === 'svg') {
			extension = 'svg';
		} else if (artifact.type === 'mermaid') {
			extension = 'mmd';
		} else if (artifact.type === 'markdown' || artifact.type === 'document') {
			extension = 'md';
		} else if (artifact.type === 'jsx' || artifact.type === 'chart') {
			extension = 'jsx';
		} else if (
			artifact.type === 'frappe-list' ||
			artifact.type === 'frappe-form' ||
			artifact.type === 'frappe-report'
		) {
			extension = 'json';
		}

		a.download = artifact.title
			? `${artifact.title.replace(/[^a-z0-9]/gi, '_')}.${extension}`
			: `artifact.${extension}`;
		a.click();
		URL.revokeObjectURL(url);
	}, [artifact]);

	const toggleFullscreen = useCallback(() => {
		setIsFullscreen((prev) => !prev);
	}, []);

	// Esc leaves fullscreen first (before the page closes the right pane). Capture
	// phase + preventDefault so the page-level Esc handler sees it as taken;
	// open menus/dialogs keep priority.
	useEffect(() => {
		if (!isFullscreen) return;
		const onKeyDown = (event: KeyboardEvent) => {
			if (event.key !== 'Escape' || event.defaultPrevented) return;
			if (document.querySelector('[role="dialog"]:not([data-pane-sheet]),[role="alertdialog"],[role="menu"],[role="listbox"]')) return;
			event.preventDefault();
			setIsFullscreen(false);
		};
		window.addEventListener('keydown', onKeyDown, true);
		return () => window.removeEventListener('keydown', onKeyDown, true);
	}, [isFullscreen]);

	const handleOpenPreview = useCallback(() => {
		if (!messageId) return;
		if (previewContent) {
			writePreviewCache(messageId, previewContent);
		} else if (artifact.type === 'jsx' || artifact.type === 'chart') {
			writePreviewCache(messageId, {
				textContent: '',
				jsxPreviews: [],
				webPreviews: [],
				artifacts: [artifact],
			});
		}
		window.open(`/huf/view/${messageId}`, '_blank', 'noopener');
	}, [messageId, previewContent, artifact]);

	const renderSource = () => (
		<BoundedBlock label={`${artifact.title || artifact.type} source`} unbounded={isFullscreen}>
			<CodeBlock
				code={artifact.content}
				language={normalizeLanguage(artifact.language)}
				showLineNumbers
			/>
		</BoundedBlock>
	);

	const renderPreview = () => {
		switch (artifact.type) {
			case 'code':
			case 'react-component':
				return (
					<BoundedBlock label={`${artifact.title || artifact.type} code`} unbounded={isFullscreen}>
						<CodeBlock
							code={artifact.content}
							language={normalizeLanguage(artifact.language)}
							showLineNumbers
						/>
					</BoundedBlock>
				);

			case 'html':
				return (
					<div className="flex flex-col gap-2">
						<AutoHeightFrame srcDoc={artifact.content} title={artifact.title || 'HTML Preview'} />
						<details className="text-xs">
							<summary className="cursor-pointer text-muted-foreground hover:text-foreground">
								View source
							</summary>
							<CodeBlock code={artifact.content} language="html" />
						</details>
					</div>
				);

			case 'svg':
				return (
					<div className="flex flex-col gap-2">
						<AutoHeightFrame srcDoc={`<style>html,body{margin:0;background:transparent}</style>${artifact.content}`} title={artifact.title || 'SVG Preview'} />
						<details className="text-xs">
							<summary className="cursor-pointer text-muted-foreground hover:text-foreground">
								View source
							</summary>
							<CodeBlock code={artifact.content} language="xml" />
						</details>
					</div>
				);

			case 'mermaid':
				return (
					<div className="flex flex-col gap-2">
						<Mermaid chart={artifact.content} />
						<details className="text-xs">
							<summary className="cursor-pointer text-muted-foreground hover:text-foreground">
								View source
							</summary>
							<CodeBlock code={artifact.content} language="mermaid" />
						</details>
					</div>
				);

			case 'video': {
				const src = artifact.content.trim();
				return <Video src={src} title={artifact.title} className="max-w-full" />;
			}

			case 'markdown':
			case 'document':
				// A DURABLE (server-owned) artifact is previewed by name via
				// get_artifact_html. In chat, most of these objects come from the
				// client-side parser instead, which mints throwaway ids of the
				// form `artifact-<timestamp>-<index>` (artifactParser.ts) - those
				// match no Artifact row. Rather than falling back to raw
				// <MessageResponse> (which prints an HTML document's <style>
				// block as literal text, see the bug this fixes), render those
				// through preview_document_html by sending the content directly.
				return isDurableArtifactId(artifact.id) ? (
					<DocumentPreview artifactName={artifact.id} />
				) : (
					<DocumentPreview
						content={artifact.content}
						language={artifact.language}
						title={artifact.title}
					/>
				);

			case 'jsx':
			case 'chart':
				return (
					<div className="flex flex-col gap-2">
						<JSXPreview jsx={artifact.content} className="min-h-[300px]">
							<div className="absolute top-2 right-2 z-10">
								<JSXPreviewExport filename={artifact.title?.replace(/[^a-z0-9]/gi, '_') || 'chart'} />
							</div>
							<div className="pt-10">
								<JSXPreviewContent />
							</div>
						</JSXPreview>
						<details className="text-xs">
							<summary className="cursor-pointer text-muted-foreground hover:text-foreground">
								View source
							</summary>
							<CodeBlock code={artifact.content} language="jsx" />
						</details>
					</div>
				);

			case 'frappe-list':
			case 'frappe-form':
			case 'frappe-report':
				return renderFrappeView(artifact.type, artifact.content);

			default:
				return (
					<pre className="whitespace-pre-wrap text-sm font-mono p-4 bg-muted/50 rounded">
						{artifact.content}
					</pre>
				);
		}
	};

	const Icon = ARTIFACT_ICONS[artifact.type] || CodeIcon;

	return (
		<Artifact
			className={cn(
				'my-4',
				isFullscreen && 'fixed inset-4 z-50 shadow-2xl',
				className
			)}
		>
			<Tabs
				value={view}
				onValueChange={(value) => setView(value as ArtifactView)}
				className="contents"
			>
			<ArtifactHeader>
				<div className="flex items-center gap-2 min-w-0 flex-1">
					<Icon className="size-4 shrink-0 text-muted-foreground" />
					<div className="min-w-0 flex-1">
						<ArtifactTitle className="truncate">
							{artifact.title || `${artifact.type} artifact`}
						</ArtifactTitle>
						{artifact.language && (
							<ArtifactDescription className="truncate">
								{artifact.language}
							</ArtifactDescription>
						)}
					</div>
				</div>
				<ArtifactActions>
					<TabsList variant="pill" size="compact" aria-label="Artifact view">
						<TabsTrigger value="preview">Preview</TabsTrigger>
						<TabsTrigger value="source">Source</TabsTrigger>
					</TabsList>
					{messageId && (artifact.type === 'jsx' || artifact.type === 'chart') && (
						<ArtifactAction
							icon={ExternalLinkIcon}
							tooltip="Open full screen"
							label="Open in new tab"
							onClick={handleOpenPreview}
						/>
					)}
					<ArtifactAction
						icon={isCopied ? CheckIcon : CopyIcon}
						tooltip={isCopied ? 'Copied!' : 'Copy'}
						label="Copy content"
						onClick={handleCopy}
					/>
					<ArtifactAction
						icon={DownloadIcon}
						tooltip="Download"
						label="Download file"
						onClick={handleDownload}
					/>
					<ArtifactAction
						icon={isFullscreen ? MinimizeIcon : MaximizeIcon}
						tooltip={isFullscreen ? 'Exit fullscreen' : 'Fullscreen'}
						label={isFullscreen ? 'Exit fullscreen' : 'Enter fullscreen'}
						onClick={toggleFullscreen}
					/>
					{onClose && <ArtifactClose onClick={onClose} />}
				</ArtifactActions>
			</ArtifactHeader>
			<ArtifactContent className={isFullscreen ? 'flex-1' : ''}>
				{/* Both panels stay in the DOM so every tab's aria-controls resolves;
				    only the active one renders its (potentially heavy) children. */}
				<TabsContent value="preview" forceMount hidden={view !== 'preview'}>
					{view === 'preview' && renderPreview()}
				</TabsContent>
				<TabsContent value="source" forceMount hidden={view !== 'source'}>
					{view === 'source' && renderSource()}
				</TabsContent>
			</ArtifactContent>
			</Tabs>
		</Artifact>
	);
}

export default ArtifactRenderer;
