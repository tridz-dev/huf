# Agent, tool and document steps inside parallel branches

By default a parallel branch (the **Run in parallel** step and `foreach` with `mode: parallel`) may only hold steps that
never touch the database: `transform`, `condition` (without app facts) and `validate`. Everything else is refused at
publish time and again at run time.

## Opt-in

Two System Manager settings in **Agent Settings**, both off by default:

1. `flow_parallel_enabled` (Allow Parallel Steps In Flows), the existing switch.
2. `flow_parallel_worker_steps_enabled` (Allow Agent, Tool And Document Steps In Parallel). Needs (1). Read fail-closed on
   the orchestrating thread only.

With both on, `agent.run`, `tool.call`, `doc.get`, `doc.create` and `doc.update` are accepted in a branch
(`WORKER_STEP_TYPES` in `huf/ai/flow/parallel/safety.py`). `send.message`, `code.run`, `flow.call`, `human.approval`,
`state.*`, `wait` and steps with a retry setting stay refused.

## What a worker step gets (`huf/ai/flow/parallel/worker_context.py`)

* Its own database connection (`frappe.init` + `connect`), the parent's user, language and test flags; a commit when
  the step returns, a rollback when it raises, `frappe.destroy` always.
* The parent's `RunBudget` (a ContextVar a new thread does not inherit). The budget object is shared, so deadline and
  spend checks apply across branches; the spend counter is not locked and may undercount slightly under contention.
* The one-step-test scope, when the parent was inside one.
* A `WorkerFlowRunProxy` instead of the `Agent Flow Run`: reads pass through, `db_set` / `save` are recorded and
  dropped (the run row is only written by the orchestrating thread), and `conversation` is `None` so concurrent
  `agent.run` branches do not share or lock one conversation.

Step records, node outputs and the merge into the run context still happen on the orchestrating thread, in branch order.

## Caveat: the same record in two branches

Each worker commits on its own connection, so branches are NOT serialized against each other. If two branches change the
same record (one Sales Order, one stock item, one Bin or ledger row), the database serializes the row writes and the
later one can fail with a lock wait or a "document has been modified" error, or silently overwrite the other's change.
Stock and accounting documents are the usual victims because posting touches shared ledger rows. Keep each branch on
different records; if branches must change the same record, use a plain (sequential) step. A branch failure follows the
step's `on_branch_error` policy, but work already committed by sibling branches is not undone.
