/** Enter submits unless it is confirming an IME composition (keyCode 229 covers Safari's late flag). */
export function isImeEnter(e: { key: string; keyCode?: number; nativeEvent?: { isComposing?: boolean; keyCode?: number } }): boolean {
  return e.key === 'Enter' && (!!e.nativeEvent?.isComposing || e.keyCode === 229 || e.nativeEvent?.keyCode === 229);
}

/** Message for a failed getUserMedia call, or null when it is not a permission problem. */
export function micErrorMessage(err: unknown): string {
  const name = err instanceof DOMException || (err && typeof err === 'object' && 'name' in err) ? String((err as { name: string }).name) : '';
  if (name === 'NotAllowedError' || name === 'SecurityError' || name === 'PermissionDeniedError') {
    return 'Microphone access is blocked. Allow it from the lock icon in the address bar, then try again.';
  }
  if (name === 'NotFoundError' || name === 'OverconstrainedError') return 'No microphone was found. Connect one and try again.';
  if (name === 'NotReadableError') return 'The microphone is in use by another app. Close it and try again.';
  return 'Could not start recording. Check your microphone and try again.';
}

const OVERLAY_SELECTOR = '[role="menu"],[role="listbox"],[role="dialog"],[role="alertdialog"],[data-radix-popper-content-wrapper]';

/** True when Esc should stop the running turn: nothing else (menu, dialog, side pane, text field) owns the key. */
export function shouldEscStop(opts: {
  key: string;
  defaultPrevented: boolean;
  canStop: boolean;
  paneOpen: boolean;
  target: EventTarget | null;
  composerEl: Element | null;
  doc?: Document;
}): boolean {
  if (opts.key !== 'Escape' || opts.defaultPrevented || !opts.canStop || opts.paneOpen) return false;
  const doc = opts.doc ?? document;
  if (doc.querySelector(OVERLAY_SELECTOR)) return false;
  const t = opts.target as HTMLElement | null;
  if (!t || t === doc.body || t === doc.documentElement) return true;
  if (opts.composerEl?.contains(t)) return true;
  const typing = t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName);
  if (typing) return false;
  const area = opts.composerEl?.closest('main, [data-chat-area]');
  return !!area && area.contains(t);
}

/** Text of the newest user message, for ArrowUp recall. */
export function lastUserText(
  messages: ReadonlyArray<{ from?: string; versions?: ReadonlyArray<{ content?: string }> }>,
): string {
  for (let i = messages.length - 1; i >= 0; i--) {
    const m = messages[i];
    if (m.from !== 'user') continue;
    const text = m.versions?.[m.versions.length - 1]?.content;
    if (text && text.trim()) return text;
  }
  return '';
}

/** ArrowUp recalls only from an empty composer with the caret at the start and no modifiers. */
export function shouldRecallLast(e: { key: string; shiftKey: boolean; altKey: boolean; ctrlKey: boolean; metaKey: boolean; nativeEvent?: { isComposing?: boolean } }, draft: string, last: string): boolean {
  return e.key === 'ArrowUp' && !e.shiftKey && !e.altKey && !e.ctrlKey && !e.metaKey && !e.nativeEvent?.isComposing && draft === '' && !!last;
}
