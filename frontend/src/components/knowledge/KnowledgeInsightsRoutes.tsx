/** Route elements for /knowledge/overview and /knowledge/:id/test (kept out of App.tsx). */
import { lazy, Suspense } from 'react';
import { PageLoader } from '@/components/PageLoader';
import { ProtectedRoute } from '@/components/ProtectedRoute';
import { UnifiedLayout } from '@/layouts/UnifiedLayout';

const OverviewPage = lazy(() => import('./overview/KnowledgeOverviewPage'));
const PlaygroundPage = lazy(() => import('./playground/KnowledgePlaygroundPage'));

export const KnowledgeOverviewRoute = (
  <ProtectedRoute>
    <UnifiedLayout breadcrumbs={[{ label: 'Knowledge', href: '/knowledge' }, { label: 'Overview' }]}>
      <Suspense fallback={<PageLoader />}>
        <OverviewPage />
      </Suspense>
    </UnifiedLayout>
  </ProtectedRoute>
);

export const KnowledgePlaygroundRoute = (
  <ProtectedRoute>
    <Suspense fallback={<PageLoader />}>
      <PlaygroundPage />
    </Suspense>
  </ProtectedRoute>
);
