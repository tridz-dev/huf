/**
 * Snippet text for display only: drops leading heading (#), quote (>), list (-, *, +, 1.) and emphasis (*) markers
 * from each line so "# Returns Policy" reads "Returns Policy". The stored passage is never changed.
 */
export function displaySnippet(text: string | null | undefined): string {
  if (!text) return '';
  return text
    .split(/\r?\n/)
    .map((line) => line.replace(/^\s*(?:(?:#{1,6}|>+|[-+]|\d+[.)])\s+|\*{1,3}(?=\S)|\*\s+)+/, '').replace(/^_{2,3}(?=\S)/, ''))
    .filter((line) => line.trim() !== '')
    .join(' ')
    .replace(/(\*\*|__)(.+?)\1/g, '$2')
    .replace(/\s{2,}/g, ' ')
    .trim();
}
