// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
	PREVIEW_CACHE_TTL_MS,
	previewCacheKey,
	readPreviewCache,
	writePreviewCache,
} from './previewCache';

const data = { textContent: 'hi', jsxPreviews: [], webPreviews: [], artifacts: [] };

describe('previewCache', () => {
	afterEach(() => {
		vi.useRealTimers();
		sessionStorage.clear();
	});

	it('round-trips once then clears', () => {
		writePreviewCache('m1', data);
		expect(readPreviewCache('m1')).toEqual(data);
		expect(sessionStorage.getItem(previewCacheKey('m1'))).toBeNull();
		expect(readPreviewCache('m1')).toBeNull();
	});

	it('expires after the TTL', () => {
		vi.useFakeTimers();
		writePreviewCache('m2', data);
		vi.advanceTimersByTime(PREVIEW_CACHE_TTL_MS + 1);
		expect(readPreviewCache('m2')).toBeNull();
	});

	it('ignores legacy unwrapped entries', () => {
		sessionStorage.setItem(previewCacheKey('m3'), JSON.stringify(data));
		expect(readPreviewCache('m3')).toBeNull();
	});
});
