export type SourceLoadErrorKind = 'not_found' | 'forbidden' | 'failed';

export interface SourceLoadError {
  kind: SourceLoadErrorKind;
  title: string;
  message: string;
}

const COPY: Record<SourceLoadErrorKind, { title: string; message: string }> = {
  not_found: {
    title: 'This source does not exist',
    message: 'It may have been deleted or renamed. Go back to the library to find it.',
  },
  forbidden: {
    title: 'You do not have access to this source',
    message: 'Ask an administrator to share it with you.',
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
  return { kind, ...COPY[kind] };
}
