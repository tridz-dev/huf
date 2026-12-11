# Decisions

A decision is a bounded choice that a model makes for Huf. Examples: pick the
support queue for a ticket, decide whether a question needs a tool, or check
whether a message is urgent. A decision can only choose among options that Huf
already allows. It cannot add tools, models, budget or permissions.

## Pages

| Page | What it is for | Guide |
|---|---|---|
| Decision models | Models, deployments and runtime settings. | [Setup wizard](setup-wizard.md), [Add a model without code](add-model-without-code.md) |
| Decision policies | The questions a policy asks, its versions and replays. | [Policies](policies.md) |
| Evaluation | Labelled cases and run reports. | [Evaluation](evaluation.md) |
| Flows | The router node in a flow. | [Flows](flows.md) |
| Agents | Binding a policy to an agent surface or the decide tool. | [Agents](agents.md) |
| API | Calling a policy from another system. | [API](api.md) |

The sidebar shows a Decisions entry under Build. Calls appear under Executions.

## Modes

Each binding and each policy run in one mode:

- **Off**: nothing runs.
- **Shadow**: the decision runs and is recorded. The answer is not used.
- **Advise**: the answer is shown to the model as a hint. The model keeps the
  full choice.
- **Enforce**: the answer is applied, inside the policy's limits.

Start with Shadow. Compare the recorded answers with what actually happened,
then move to Advise or Enforce.

## Kill switch

Decisions can be turned off for the whole site in Settings. When it is off,
every page shows a banner and every run is refused with a clear reason. No
agent or flow fails silently.

## Permissions

| You can | Needs |
|---|---|
| Run a published policy and see your own calls | Decision run |
| Create and publish policies, eval sets and replays | Decision author |
| Add models, keys and deployments, change API access, pin deployments | Decision admin |

Buttons you cannot use are hidden or disabled, with the reason shown next to
them.

## Unverified

- Screenshots and exact menu labels are added once the UI lands. Labels in
  these guides follow the contract and may change.
