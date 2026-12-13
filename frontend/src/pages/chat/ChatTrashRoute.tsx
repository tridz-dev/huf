import { lazy, Suspense } from 'react';
import { ProtectedRoute } from '../../components/ProtectedRoute';
import { PageLoader } from '../../components/PageLoader';
import { UnifiedLayout } from '../../layouts/UnifiedLayout';

const ChatTrashPage = lazy(() => import('./ChatTrashPage'));

export default function ChatTrashRoute() {
  return (
    <ProtectedRoute>
      <UnifiedLayout hideHeader hideRail>
        <Suspense fallback={<PageLoader />}>
          <ChatTrashPage />
        </Suspense>
      </UnifiedLayout>
    </ProtectedRoute>
  );
}
