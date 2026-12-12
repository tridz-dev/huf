/**
 * Helper component that parses and renders message content with artifacts, web previews,
 * JSX previews, and structured UI components.
 * Extracts <ui-component>, <artifact>, <web-preview>, and <jsx-preview> tags from content
 * and renders them as components.
 * Parse order: UI components → JSX previews → web previews → artifacts.
 */

import { MessageResponse } from '@/components/ai-elements/message';
import { ArtifactRenderer } from './ArtifactRenderer';
import { WebPreviewRenderer } from './WebPreviewRenderer';
import { JSXPreviewRenderer } from './JSXPreviewRenderer';
import { UIComponentRenderer } from './ui-components/UIComponentRenderer';
import { hasArtifacts } from '@/utils/artifactParser';
import { hasWebPreviews } from '@/utils/webPreviewParser';
import { hasJSXPreviews } from '@/utils/jsxPreviewParser';
import { parseMessagePreviewContent, unwrapJsonWrappedAnswer } from '@/utils/messageContentParser';
import { decodeHtmlEntities } from '@/utils/decodeHtmlEntities';
import { hideUnterminatedArtifact, stripStyleBlocks } from '@/utils/text/messageTextSafety';
import { parseUIComponents, hasUIComponents } from './ui-components/uiComponentParser';
import type { ParsedUIComponent } from '@/types/artifact.types';
import { CitationPill } from '@/components/knowledge/run/CitationPill';
import { hideCitationMarkers } from './stream/streamTools';
import { CITE_PREFIX, linkCitations } from '@/lib/knowledge/linkCitations';
import { hasSourcesTail, linkFilenameCitations, stripSourcesTail } from '@/lib/knowledge/citedState';
import type { Citation } from '@/lib/knowledge/citations';

interface MessageContentWithArtifactsProps {
	content: string;
	/** Agent Message document name for preview links */
	messageId: string;
	/** Knowledge citations for this answer: `[n]` markers render as hoverable pills. */
	citations?: Citation[];
	/** Citations not loaded yet: keep `[n]` markers out of sight instead of flashing raw text. */
	hideMarkers?: boolean;
	/** Message metadata; `answer_sources_tail: true` hides the renumbered trailing "Sources:" list. */
	metadata?: unknown;
}

export function MessageContentWithArtifacts({ content, messageId, citations, hideMarkers, metadata }: MessageContentWithArtifactsProps) {
	const rawContent = unwrapJsonWrappedAnswer(decodeHtmlEntities(content));
	const tailStripped = hasSourcesTail(metadata) ? stripSourcesTail(rawContent) : rawContent;
	// An artifact still streaming (or malformed) has no closing tag: never print its body as prose.
	const { text: decodedContent, incomplete: hasIncompleteArtifact } = hideUnterminatedArtifact(tailStripped);
	const incompleteNote = hasIncompleteArtifact ? (
		<p className="text-micro text-steel" role="status" data-testid="artifact-incomplete">
			Artifact incomplete
		</p>
	) : null;
	const cited = citations?.length
		? {
				text: linkFilenameCitations(linkCitations(decodedContent, citations.map((c) => c.n)), citations),
				components: {
					a: ({ href, children, ...rest }: React.ComponentProps<'a'>) => {
						const n = href?.startsWith(CITE_PREFIX) ? Number(href.slice(CITE_PREFIX.length)) : NaN;
						return Number.isNaN(n) ? <a href={href} {...rest}>{children}</a> : <CitationPill n={n} citation={citations.find((c) => c.n === n)} />;
					},
				},
			}
		: null;

	const contentHasArtifacts = hasArtifacts(decodedContent);
	const contentHasWebPreviews = hasWebPreviews(decodedContent);
	const contentHasJSXPreviews = hasJSXPreviews(decodedContent);
	const contentHasUIComponents = hasUIComponents(decodedContent);

	if (!contentHasArtifacts && !contentHasWebPreviews && !contentHasJSXPreviews && !contentHasUIComponents) {
		return (
			<>
				<div className="min-w-0 max-w-full overflow-x-auto">
					<MessageResponse components={cited?.components}>
						{stripStyleBlocks(cited?.text ?? (hideMarkers ? hideCitationMarkers(decodedContent) : decodedContent))}
					</MessageResponse>
				</div>
				{incompleteNote}
			</>
		);
	}

	// Extract UI components first so the shared preview pipeline never sees
	// <ui-component> tags (parse order: UI → JSX → web-preview → artifact).
	let uiComponents: ParsedUIComponent[] = [];
	let remainingContent = decodedContent;
	if (contentHasUIComponents) {
		const parsedUI = parseUIComponents(decodedContent);
		uiComponents = parsedUI.components;
		remainingContent = parsedUI.text;
	}

	const parsed = parseMessagePreviewContent(remainingContent);
	const { textContent, jsxPreviews, webPreviews, artifacts } = parsed;

	return (
		<>
			{textContent && textContent.trim() && (
				<div className="min-w-0 max-w-full overflow-x-auto">
					<MessageResponse>{stripStyleBlocks(textContent)}</MessageResponse>
				</div>
			)}

			{uiComponents.map((comp, idx) => (
				<UIComponentRenderer key={`${messageId}-ui-${idx}`} component={comp} />
			))}

			{jsxPreviews.map((preview, idx) => (
				<JSXPreviewRenderer
					key={`${messageId}-jsx-${idx}`}
					preview={preview}
					messageId={messageId}
				/>
			))}

			{webPreviews.map((preview, idx) => (
				<WebPreviewRenderer key={`${messageId}-preview-${idx}`} preview={preview} />
			))}

			{artifacts.map((artifact) => (
				<ArtifactRenderer
					key={`${messageId}-${artifact.id}`}
					artifact={artifact}
					messageId={messageId}
				/>
			))}
			{incompleteNote}
		</>
	);
}
