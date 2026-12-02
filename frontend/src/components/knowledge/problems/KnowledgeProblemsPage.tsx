import { PageFrame } from '@/layouts/PageFrame';
import { KnowledgeTabs } from '../KnowledgeTabs';
import { ProblemsView } from './ProblemsView';
import { useProblemCount } from './useProblems';

export default function KnowledgeProblemsPage() {
  const count = useProblemCount(true);
  return (
    <PageFrame>
      <KnowledgeTabs problems={count} />
      <ProblemsView />
    </PageFrame>
  );
}
