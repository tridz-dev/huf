/** /knowledge/overview: the RAG dashboard (n01). */
import { Plus } from 'lucide-react';
import { Link } from 'react-router-dom';
import { PageFrame } from '@/layouts/PageFrame';
import { Button } from '@/components/ui/button';
import { KnowledgeOverview } from '@/components/knowledge/overview/KnowledgeOverview';
import { KnowledgeTabs } from '@/components/knowledge/KnowledgeTabs';

export default function KnowledgeOverviewPage() {
  return (
    <PageFrame
      tabs={<KnowledgeTabs />}
      actions={
        <Button asChild size="sm">
          <Link to="/knowledge?new=1"><Plus className="mr-2 h-4 w-4" />New knowledge source</Link>
        </Button>
      }
    >
      <h1 className="sr-only">Knowledge overview</h1>
      <KnowledgeOverview />
    </PageFrame>
  );
}
