import { useState } from 'react';
import { MoreHorizontal, Workflow } from 'lucide-react';
import { ProposeProcedureDialog } from '@/components/ProposeProcedureDialog';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';

/** A procedure is a repeatable sequence of steps: a single tool call is not worth proposing one. */
export const MIN_TOOL_CALLS_FOR_PROCEDURE = 2;

interface ProposeProcedureActionProps {
  agentRunName: string;
}

/**
 * Action menu for a tool-group row of a completed assistant turn with at least
 * MIN_TOOL_CALLS_FOR_PROCEDURE tool calls (see ChatMessage.tsx). It replaces the
 * old always-visible "Check for a procedure" chip: a rare builder action does not
 * need a line under every answer. The trigger is a real button (keyboard and
 * touch reachable); the menu item opens ProposeProcedureDialog, which does the
 * propose-then-accept round trip against huf.ai.procedure.proposal.
 *
 * Labeled "Check for a procedure", not "Save as procedure": eligibility is only
 * known server-side, after the dialog opens, so this is framed as a check.
 */
export function ProposeProcedureAction({ agentRunName }: ProposeProcedureActionProps) {
  const [open, setOpen] = useState(false);

  return (
    <>
      <DropdownMenu modal={false}>
        <DropdownMenuTrigger asChild>
          <button
            type="button"
            aria-label="Tool call actions"
            className="inline-flex size-7 shrink-0 items-center justify-center rounded-md text-steel-soft transition-colors hover:bg-paper-deep hover:text-ink focus-visible:outline focus-visible:outline-2 focus-visible:outline-ring"
          >
            <MoreHorizontal className="size-[14px]" aria-hidden="true" />
          </button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-64">
          <DropdownMenuItem
            onSelect={() => {
              // Let the menu finish closing before the dialog takes focus.
              setTimeout(() => setOpen(true), 0);
            }}
            className="gap-2 text-chat-ui"
          >
            <Workflow className="size-[14px] shrink-0" aria-hidden="true" />
            <span className="flex flex-col">
              <span>Check for a procedure</span>
              <span className="text-micro text-steel-soft">Turn these steps into a reusable procedure, if they can be repeated safely.</span>
            </span>
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      {open && (
        <ProposeProcedureDialog agentRunName={agentRunName} open={open} onOpenChange={setOpen} />
      )}
    </>
  );
}
