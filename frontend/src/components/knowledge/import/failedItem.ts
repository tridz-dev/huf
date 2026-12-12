/** The one place the "failed item" wording lives, so every surface says the same thing. */

/** Sentence for a single item that could not be read, by what it is. */
export function failedItemSentence(kind: 'page' | 'file'): string {
  return `We could not read this ${kind}.`;
}

/** Sentence for a count of items that could not be read: "This page could not be read." for one, "3 documents ..." for more. */
export function failedCountSentence(count: number, noun: 'document' | 'page' = 'document'): string {
  return count === 1 ? `This ${noun} could not be read.` : `${count.toLocaleString()} ${noun}s could not be read.`;
}
