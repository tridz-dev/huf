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
