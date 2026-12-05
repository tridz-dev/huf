# Flows: router node

A flow can route a run with a decision. Add a **Decision router** node from the
palette. Its inspector asks for:

- **Policy**: picked from published policies. The picker shows each policy's
  questions.
- **State**: map each state key the policy needs to a value from the flow.
- **Mode**: Shadow, Advise or Enforce.
- **Fallback branch**: where the run goes when the decision fails or abstains.

Each choice in the policy becomes one outgoing branch automatically. Connect
each branch to the next step.

## Pinned versions

When a flow run first reaches the router, it pins the policy version. Publishing
a new version does not change runs that are already in progress.

## Errors and fallback

If the decision errors, times out or is blocked, the run follows the fallback
branch. A flow never stops silently on a decision error. The run history shows
the reason and links to the call.

## Approvals

A decision never grants an approval. Approval rules in the flow still apply
after the router picks a branch.

## Unverified

- Node palette label and the exact inspector field names follow the contract.
