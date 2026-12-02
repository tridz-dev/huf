import { PageFrame } from '@/layouts/PageFrame';
import { KnowledgeTabs } from '../KnowledgeTabs';
import { ProblemsView } from './ProblemsView';

export default function KnowledgeProblemsPage() {
  return (
    <PageFrame tabs={<KnowledgeTabs />}>
      <ProblemsView />
    </PageFrame>
  );
}
