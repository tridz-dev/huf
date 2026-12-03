/** /knowledge/:id/test: the retrieval playground (n02). Replaces the dead `#test` hash. */
import { useEffect, useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { UnifiedLayout } from '@/layouts/UnifiedLayout';
import { PageFrame } from '@/layouts/PageFrame';
import { useResourceAccess } from '@/hooks/permissions/useResourceAccess';
import { getKnowledgeSource } from '@/services/knowledgeApi';
import { KnowledgePlayground } from '@/components/knowledge/playground/KnowledgePlayground';
import { SourceTabs } from '@/components/knowledge/playground/SourceTabs';
import type { KnowledgeSourceDoc } from '@/types/knowledge.types';

export default function KnowledgePlaygroundPage() {
  const { id = '' } = useParams<{ id: string }>();
  const [params] = useSearchParams();
  const access = useResourceAccess('knowledge');
  const [source, setSource] = useState<KnowledgeSourceDoc | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let alive = true;
    setFailed(false);
    getKnowledgeSource(id)
      .then((doc) => alive && setSource(doc))
      .catch(() => alive && setFailed(true));
    return () => {
      alive = false;
    };
  }, [id]);

  const label = source?.source_name || id;
  return (
    <UnifiedLayout breadcrumbs={[{ label: 'Knowledge', href: '/knowledge' }, { label, href: `/knowledge/${encodeURIComponent(id)}` }, { label: 'Test' }]}>
      <PageFrame title={label} tabs={<SourceTabs knowledgeSource={id} active="test" />}>
        {failed ? (
          <p role="alert" className="text-ui-text text-steel">
            We could not load this source. <Link className="text-signal-ink underline" to="/knowledge">Back to Knowledge</Link>
          </p>
        ) : (
          <KnowledgePlayground knowledgeSource={id} sourceLabel={label} initialQuery={params.get('q') ?? ''} canWrite={access.canWrite} />
        )}
      </PageFrame>
    </UnifiedLayout>
  );
}
