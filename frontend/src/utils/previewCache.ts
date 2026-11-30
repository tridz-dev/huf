/**
 * SessionStorage bridge for same-session full-screen preview opens.
 * Stashes parsed preview data before navigating to /huf/view/:messageId.
 *
 * Data classification: the payload is the assistant's rendered message content
 * (text, JSX/web preview and artifact source) already shown to this user. It
 * never contains credentials, tokens or keys. It is kept only in per-tab
 * sessionStorage, is consumed on first read and expires after PREVIEW_CACHE_TTL_MS.
 */

import type { ParsedMessageContent } from '@/utils/messageContentParser';

const KEY_PREFIX = 'huf-preview:';
export const PREVIEW_CACHE_TTL_MS = 60_000;

export function previewCacheKey(messageId: string): string {
	return `${KEY_PREFIX}${messageId}`;
}

export function writePreviewCache(messageId: string, data: ParsedMessageContent): void {
	try {
		sessionStorage.setItem(previewCacheKey(messageId), JSON.stringify({ expiresAt: Date.now() + PREVIEW_CACHE_TTL_MS, data }));
	} catch {
		// sessionStorage may be unavailable or full
	}
}

export function readPreviewCache(messageId: string): ParsedMessageContent | null {
	try {
		const raw = sessionStorage.getItem(previewCacheKey(messageId));
		if (!raw) return null;
		sessionStorage.removeItem(previewCacheKey(messageId));
		const entry = JSON.parse(raw) as { expiresAt?: number; data?: ParsedMessageContent };
		if (!entry || typeof entry.expiresAt !== 'number' || Date.now() > entry.expiresAt) return null;
		return entry.data ?? null;
	} catch {
		return null;
	}
}
