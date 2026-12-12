/**
 * Helper component that parses and renders message content with artifacts, web previews, and JSX previews.
 * Extracts <artifact>, <web-preview>, and <jsx-preview> tags from content and renders them as components.
 */

import { MessageResponse } from '@/components/ai-elements/message';
import { ArtifactRenderer } from './ArtifactRenderer';
import { WebPreviewRenderer } from './WebPreviewRenderer';
import { JSXPreviewRenderer } from './JSXPreviewRenderer';
import { hasArtifacts } from '@/utils/artifactParser';
import { hasWebPreviews } from '@/utils/webPreviewParser';
import { hasJSXPreviews } from '@/utils/jsxPreviewParser';
import { parseMessagePreviewContent, unwrapJsonWrappedAnswer } from '@/utils/messageContentParser';
import { decodeHtmlEntities } from '@/utils/decodeHtmlEntities';
import { hideUnterminatedArtifact, stripStyleBlocks } from '@/utils/messageTextSafety';

interface MessageContentWithArtifactsProps {
	content: string;
	/** Agent Message document name for preview links */
	messageId: string;
}

export function MessageContentWithArtifacts({ content, messageId }: MessageContentWithArtifactsProps) {
	// An artifact still streaming (or malformed) has no closing tag: never print its body as prose.
	const { text: safeContent, incomplete: hasIncompleteArtifact } = hideUnterminatedArtifact(
		unwrapJsonWrappedAnswer(decodeHtmlEntities(content))
	);
	const decodedContent = safeContent;
	const incompleteNote = hasIncompleteArtifact ? (
		<p className="text-micro text-steel" role="status" data-testid="artifact-incomplete">
			Artifact incomplete
		</p>
	) : null;

	const contentHasArtifacts = hasArtifacts(decodedContent);
	const contentHasWebPreviews = hasWebPreviews(decodedContent);
	const contentHasJSXPreviews = hasJSXPreviews(decodedContent);

	if (!contentHasArtifacts && !contentHasWebPreviews && !contentHasJSXPreviews) {
		return (
			<>
				<div className="min-w-0 max-w-full overflow-x-auto">
					<MessageResponse>{stripStyleBlocks(decodedContent)}</MessageResponse>
				</div>
				{incompleteNote}
			</>
		);
	}

	const parsed = parseMessagePreviewContent(decodedContent);
	const { textContent, jsxPreviews, webPreviews, artifacts } = parsed;

	return (
		<>
			{textContent && textContent.trim() && (
				<div className="min-w-0 max-w-full overflow-x-auto">
					<MessageResponse>{stripStyleBlocks(textContent)}</MessageResponse>
				</div>
			)}

			{jsxPreviews.map((preview, idx) => (
				<JSXPreviewRenderer
					key={`${messageId}-jsx-${idx}`}
					preview={preview}
					messageId={messageId}
					previewContent={parsed}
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
					previewContent={parsed}
				/>
			))}
			{incompleteNote}
		</>
	);
}
