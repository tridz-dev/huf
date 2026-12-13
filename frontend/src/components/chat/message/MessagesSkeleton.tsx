import { Skeleton } from '@/components/ui/skeleton';

/** Placeholder rows while history loads; announced to assistive tech as a status. */
export function MessagesSkeleton() {
    return (
        <div role="status" aria-live="polite" aria-label="Loading messages" className="flex flex-col gap-6 py-6" data-testid="messages-skeleton">
            <span className="sr-only">Loading messages</span>
            <Skeleton className="ml-auto h-9 w-2/5" />
            <div className="flex flex-col gap-2">
                <Skeleton className="h-4 w-4/5" />
                <Skeleton className="h-4 w-3/5" />
                <Skeleton className="h-4 w-2/5" />
            </div>
            <Skeleton className="ml-auto h-9 w-1/3" />
            <div className="flex flex-col gap-2">
                <Skeleton className="h-4 w-3/4" />
                <Skeleton className="h-4 w-1/2" />
            </div>
        </div>
    );
}
