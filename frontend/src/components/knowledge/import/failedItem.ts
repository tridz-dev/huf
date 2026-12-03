/** The one place the "failed item" wording lives, so every surface says the same thing. */

/** Sentence for a single item that could not be read, by what it is. */
export function failedItemSentence(kind: 'page' | 'file'): string {
  return `We could not read this ${kind}.`;
}

/** Sentence for a count of documents that could not be read. */
export function failedCountSentence(count: number): string {
  return `${count.toLocaleString()} ${count === 1 ? 'document' : 'documents'} could not be read.`;
}
