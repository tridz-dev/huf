import { Suspense, type ComponentProps, type ReactNode } from 'react';
import { ProtectedRoute } from '../ProtectedRoute';
import { UnifiedLayout } from '../../layouts/UnifiedLayout';
import { PageLoader } from '../PageLoader';

type GuardProps = Omit<ComponentProps<typeof ProtectedRoute>, 'children'>;

/** ProtectedRoute + UnifiedLayout + lazy Suspense boundary shared by the plain app routes. */
export function GuardedPage({ children, ...guard }: GuardProps & { children: ReactNode }) {
  return (
    <ProtectedRoute {...guard}>
      <UnifiedLayout>
        <Suspense fallback={<PageLoader />}>{children}</Suspense>
      </UnifiedLayout>
    </ProtectedRoute>
  );
}
