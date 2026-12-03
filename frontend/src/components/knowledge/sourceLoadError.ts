export type SourceLoadErrorKind = 'not_found' | 'forbidden' | 'failed';

export interface SourceLoadError {
  kind: SourceLoadErrorKind;
  title: string;
  message: string;
  /** Raw error text, shown small under the plain message. */
  detail: string;
}

const COPY: Record<SourceLoadErrorKind, { title: string; message: string }> = {
  not_found: {
    title: 'Knowledge source not found',
    message: 'We could not load this knowledge source. It may have been deleted or renamed. Nothing has been changed.',
  },
  forbidden: {
    title: 'You do not have access to this source',
    message: 'You may not have permission to view it. Nothing has been changed. Ask an administrator for access.',
  },
  failed: {
    title: 'Could not load this source',
    message: 'Check your connection and try again. Nothing was changed.',
  },
};

/** Classify a failed getKnowledgeSource call so the page never shows an editable create form. */
export function classifySourceLoadError(error: unknown): SourceLoadError {
  const e = error as { exceptionType?: string; message?: string; httpStatus?: number } | null;
  const text = `${e?.exceptionType ?? ''} ${e?.message ?? ''}`.toLowerCase();
  let kind: SourceLoadErrorKind = 'failed';
  if (e?.httpStatus === 404 || /doesnotexist|not found|does not exist/.test(text)) kind = 'not_found';
  else if (e?.httpStatus === 403 || /permission|not permitted|forbidden/.test(text)) kind = 'forbidden';
  return { kind, ...COPY[kind], detail: String(e?.message ?? '').slice(0, 200) };
}
