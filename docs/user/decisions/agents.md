# Agents: bindings and the decide tool

An agent can use decisions in two ways.

## Surface bindings

Open the agent, then the **Abilities** tab. The **Decision policies** section
lists each surface (the place where a policy can take part):

- tool selection, skill selection, procedure selection,
- RAG filter, model routing, context relevance,
- input guardrail, output guardrail, output verification,
- agent routing (Hub Orchestrator only).

![Decision policies on the Abilities tab](img/agent-bindings.png)

For each surface, pick a policy and a mode. Every surface is off until you do.
Only policies you are allowed to run can be bound.

| Mode | What happens |
| --- | --- |
| Off | The binding does nothing. |
| Shadow | The policy runs in the background and is only logged. The agent never sees the answer. Start here. |
| Advise | The agent sees a labelled suggestion and still chooses freely. Offered on tool, skill, procedure, RAG filter and agent routing surfaces only. |
| Enforce | The answer is applied. If the policy times out or fails, the agent carries on as usual. |

An optional **Time limit (ms)** overrides the default for that surface.

## The decide tool

The **Agent Tool** surface lets the agent ask a policy a question during a
conversation through the `decide` tool. You can bind several policies here, one
row each. Turn on **Also expose as its own tool** to give a policy a tool of its
own, so the agent does not have to pick it by name.

On this surface there is no Advise mode: the tool answer is the advice. In
Shadow the agent can call the tool, but the answer is only logged. In Enforce
the agent gets the answer and may use it or ignore it.

The tool's result includes a trace, and the chat shows a chip that links to the
decision call. Decisions made through the tool and through bindings are recorded
against the agent run and the conversation. Open **Executions > Decisions** to
see them.

## Permissions

An agent runs decisions as its run user. Saving a binding to a policy that the
saving user cannot run is refused.

## Unverified

- The trace chip wording and the list of surfaces follow the contract and may
  change with the chat lane.
