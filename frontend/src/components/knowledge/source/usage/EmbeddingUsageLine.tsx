import { useEffect, useState } from 'react';
import { getKnowledgeSource } from '@/services/knowledgeApi';
import { formatEmbeddingUsage } from './embeddingUsage';

/** Small header line: total embedding tokens (and estimated cost) spent indexing this source. */
export function EmbeddingUsageLine({ knowledgeSource, refreshKey }: { knowledgeSource: string; refreshKey?: number }) {
  const [text, setText] = useState('');

  useEffect(() => {
    let alive = true;
    getKnowledgeSource(knowledgeSource)
      .then((doc) => alive && setText(formatEmbeddingUsage(doc.embedding_tokens, doc.embedding_cost)))
      .catch(() => alive && setText(''));
    return () => {
      alive = false;
    };
  }, [knowledgeSource, refreshKey]);

  if (!text) return null;
  return (
    <details className="mb-4 text-xs text-steel" data-testid="embedding-usage-details">
      <summary className="cursor-pointer select-none">Technical details</summary>
      <p className="mt-1" data-testid="embedding-usage">
        {text}
      </p>
    </details>
  );
}
