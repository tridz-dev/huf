import { PageFrame } from '@/layouts/PageFrame';
import { KnowledgeTabs } from '@/components/knowledge/KnowledgeTabs';
import { ProblemsView } from '@/components/knowledge/problems/ProblemsView';
import { useProblemCount } from '@/components/knowledge/problems/useProblems';

export default function KnowledgeProblemsPage() {
  const count = useProblemCount(true);
  return (
    <PageFrame>
      <KnowledgeTabs problems={count} />
      <ProblemsView />
    </PageFrame>
  );
}
