import { useResourceAccess } from '@/hooks/permissions/useResourceAccess';
import { createPortal } from 'react-dom';
import { Plus } from 'lucide-react';
import { Navigate, useNavigate, useSearchParams } from 'react-router-dom';
import { Button } from './ui/button';

export function KnowledgeHeaderActions() {
  const navigate = useNavigate();

  const { canCreate } = useResourceAccess('knowledge');
  const handleNew = () => {
    navigate('/knowledge?new=1');
  };

  if (!canCreate) return null;

  return (
    <>
      <Button variant="display" onClick={handleNew} size="sm" className="hidden sm:inline-flex">
        <Plus className="w-4 h-4 mr-2" />
        New knowledge source
      </Button>
      {/* Phones: a floating action button keeps the header row free for the breadcrumb and bell. */}
      {createPortal(
        <button
          type="button"
          onClick={handleNew}
          aria-label="New knowledge source"
          data-testid="new-source-fab"
          className="fixed right-4 z-40 flex h-14 w-14 items-center justify-center rounded-full bg-ink text-paper shadow-lg sm:hidden"
          style={{ bottom: 'calc(1rem + env(safe-area-inset-bottom, 0px))' }}
        >
          <Plus className="h-6 w-6" aria-hidden />
        </button>,
        document.body,
      )}
    </>
  );
}

/** /knowledge/new is now a dialog on /knowledge; keep the old URL (and ?agent) working. */
export function NewKnowledgeRedirect() {
  const [params] = useSearchParams();
  const next = new URLSearchParams(params);
  next.set('new', '1');
  return <Navigate to={`/knowledge?${next.toString()}`} replace />;
}
