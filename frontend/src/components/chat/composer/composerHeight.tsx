// Height rules for the chat composer textarea.
// Desktop keeps the original 60-200px auto-grow. On phone width the cap snaps to a whole number
// of lines (5) so the last visible line is never cut off mid-line, and the composer can show a
// scroll cue when the draft is longer than the box.

export const COMPOSER_MIN_HEIGHT = 60;
export const COMPOSER_DESKTOP_MAX_HEIGHT = 200;
export const COMPOSER_PHONE_LINES = 5;
export const PHONE_MEDIA_QUERY = '(max-width: 639px)';

export function isPhoneWidth(): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return false;
  return window.matchMedia(PHONE_MEDIA_QUERY).matches;
}

export function composerMaxHeight(phone: boolean, lineHeightPx: number, verticalPaddingPx: number): number {
  if (!phone) return COMPOSER_DESKTOP_MAX_HEIGHT;
  const line = lineHeightPx > 0 ? lineHeightPx : 20;
  return Math.max(COMPOSER_MIN_HEIGHT, Math.ceil(COMPOSER_PHONE_LINES * line + verticalPaddingPx));
}

export function measureTextarea(textarea: HTMLTextAreaElement): { lineHeight: number; verticalPadding: number } {
  const cs = window.getComputedStyle(textarea);
  const fontSize = parseFloat(cs.fontSize) || 13;
  const lh = parseFloat(cs.lineHeight);
  return {
    lineHeight: Number.isFinite(lh) ? lh : fontSize * 1.5,
    verticalPadding: (parseFloat(cs.paddingTop) || 0) + (parseFloat(cs.paddingBottom) || 0),
  };
}

/** Sizes the textarea for its measured scrollHeight; returns true when a phone draft overflows the cap. */
export function applyComposerHeight(textarea: HTMLTextAreaElement, scrollHeight: number, minHeight: number): boolean {
  const phone = isPhoneWidth();
  const { lineHeight, verticalPadding } = measureTextarea(textarea);
  const maxHeight = composerMaxHeight(phone, lineHeight, verticalPadding);
  textarea.style.maxHeight = `${maxHeight}px`;
  textarea.style.height = `${Math.min(Math.max(scrollHeight, minHeight), maxHeight)}px`;
  const overflowing = scrollHeight > maxHeight;
  textarea.style.overflowY = overflowing ? 'auto' : 'hidden';
  return phone && overflowing;
}

export function ComposerScrollCue() {
  return (
    <p id="chat-composer-scroll-cue" data-testid="composer-scroll-cue" className="px-[13px] pb-1 text-micro text-steel sm:hidden">
      Long message: scroll the box to read it all
    </p>
  );
}
