/** /knowledge/overview: the RAG dashboard (n01). */
import { Plus } from 'lucide-react';
import { Link } from 'react-router-dom';
import { PageFrame } from '@/layouts/PageFrame';
import { Button } from '@/components/ui/button';
import { KnowledgeOverview } from '@/components/knowledge/overview/KnowledgeOverview';
import { KnowledgeTabs } from '@/components/knowledge/overview/KnowledgeTabs';

export default function KnowledgeOverviewPage() {
  return (
    <PageFrame
      title="Knowledge"
      tabs={<KnowledgeTabs active="overview" />}
      actions={
        <Button asChild size="sm">
          <Link to="/knowledge?new=1"><Plus className="mr-2 h-4 w-4" />New knowledge source</Link>
        </Button>
      }
    >
      <KnowledgeOverview />
    </PageFrame>
  );
}
