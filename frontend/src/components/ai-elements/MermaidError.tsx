import { AlertCircle } from "lucide-react";
import { Button } from "@/components/ui/button";

/** Readable fallback when a mermaid block can't be drawn: what failed, the source, and a retry. */
export function MermaidError({
  error,
  chart,
  retry,
}: {
  error: string;
  chart: string;
  retry: () => void;
}) {
  return (
    <div
      role="alert"
      className="my-4 rounded-lg border border-destructive/40 bg-destructive/10 p-3 text-ui-text"
      data-testid="mermaid-error"
    >
      <div className="flex items-start gap-2">
        <AlertCircle className="mt-0.5 size-4 shrink-0 text-destructive" aria-hidden="true" />
        <div className="min-w-0 flex-1">
          <p className="font-medium text-destructive">This diagram couldn&apos;t be drawn</p>
          <p className="mt-0.5 whitespace-pre-wrap break-words text-micro text-steel">{error}</p>
          <details className="mt-2">
            <summary className="cursor-pointer text-micro text-steel">Show diagram source</summary>
            <pre className="mt-1 overflow-x-auto rounded bg-paper-deep p-2 text-micro">{chart}</pre>
          </details>
          <Button type="button" variant="outline" size="sm" className="mt-2 h-7 text-xs" onClick={retry}>
            Try again
          </Button>
        </div>
      </div>
    </div>
  );
}
