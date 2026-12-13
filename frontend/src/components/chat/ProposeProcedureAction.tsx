import { useState } from 'react';
import { Workflow } from 'lucide-react';
import { ProposeProcedureDialog } from '@/components/ProposeProcedureDialog';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';

/** A procedure is a repeatable sequence of steps: a single tool call is not worth proposing one. */
export const MIN_TOOL_CALLS_FOR_PROCEDURE = 2;

interface ProposeProcedureActionProps {
  agentRunName: string;
}

/**
 * "Check for a procedure" suggestion for a completed assistant turn that involved at
 * least one tool call (see ChatMessage.tsx, which only renders this when
 * `message.tools` is non-empty). Opens ProposeProcedureDialog, which does the actual
 * propose-then-accept round trip against huf.ai.procedure.proposal.
 *
 * Deliberately NOT hover-gated like the copy/thumbs/retry row: this points at a feature
 * most users don't know exists yet, so it stays visible with its own label rather than
 * hiding behind hover as a bare icon (which read as a stray, unexplained control).
 *
 * Labeled "Check for a procedure", not "Save as procedure": eligibility is only known
 * server-side, after the dialog opens (huf.ai.procedure.proposal is deliberately
 * conservative -- e.g. one tool argument the model picked with no traceable source
 * anywhere in the run disqualifies the whole thing, see procedure/proposal.py). A
 * confident "Save" button that then tells you "actually, no" reads as a broken
 * promise; framing this as a check the user is choosing to run sets the right
 * expectation up front.
 */
export function ProposeProcedureAction({ agentRunName }: ProposeProcedureActionProps) {
  const [open, setOpen] = useState(false);

  return (
    <>
      <TooltipProvider delayDuration={200}>
        <Tooltip>
          <TooltipTrigger asChild>
            <button
              type="button"
              onClick={() => setOpen(true)}
              aria-describedby="propose-procedure-hint"
              className="inline-flex items-center gap-1.5 rounded-md px-1.5 py-0.5 text-micro text-steel-soft transition-colors hover:bg-paper-deep hover:text-ink"
            >
              <Workflow className="size-[13px]" />
              Check for a procedure
            </button>
          </TooltipTrigger>
          <TooltipContent className="max-w-64">
            Turn the steps this answer took into a reusable procedure. Huf checks whether they can be repeated safely.
          </TooltipContent>
        </Tooltip>
      </TooltipProvider>
      <span id="propose-procedure-hint" className="sr-only">
        Turn the steps this answer took into a reusable procedure.
      </span>
      {open && (
        <ProposeProcedureDialog agentRunName={agentRunName} open={open} onOpenChange={setOpen} />
      )}
    </>
  );
}
