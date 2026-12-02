import { PageFrame } from '@/layouts/PageFrame';
import { KnowledgeTabs } from '../KnowledgeTabs';
import { ProblemsView } from './ProblemsView';

export default function KnowledgeProblemsPage() {
  return (
    <PageFrame title="Knowledge" tabs={<KnowledgeTabs />}>
      <ProblemsView />
    </PageFrame>
  );
}
