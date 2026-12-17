# Agents

An agent is a configured AI worker: a model, instructions, the tools it may use, the knowledge it can search, and who may talk to it. Agents live at `/agents` in the Huf app. Flows, triggers and channels (such as WhatsApp) all run agents.

## The list

The Agents page lists your agents as cards with badges for what each one has switched on (Chat, Template, Multi-run, Prompt cache, Guest). You can search, and filter by **All agents**, **Chat enabled** or **Automation only**. **New agent** (header) is shown only to people who may create agents.

![Agents list](../screenshots/agents/01-list.png)

## The editor

Open an agent (`/agents/:id`) to edit it. The form has five tabs, with a **Try it** panel beside them so you can test changes as you make them:

| Tab | What it holds |
|---|---|
| Setup | Instructions (written here or linked from a reusable prompt), name, provider and model |
| Abilities | Knowledge sources the agent can search, plus its actions: tools and connected MCP servers |
| Channels | Where the agent is reachable (chat, WhatsApp, embed and similar) |
| Access | Who may use it (all users, guests, specific users or roles) |
| Advanced | Context strategy, history limit and other tuning |

![Setup tab with the Try it panel](../screenshots/agents/11-setup.png)

### Abilities tab

The Abilities tab lists the knowledge sources attached to the agent, with a knowledge budget per answer. Add an existing source, or create a new one from there. Sources themselves are managed on the Knowledge page; see [knowledge.md](knowledge.md).

![Abilities tab: knowledge and actions](../screenshots/agents/12-abilities.png)

Under Actions you attach tools and connect tool servers (MCP). Tools that need a person's approval say so. Data table tools created from a table's **Agent access** setting appear here too; see [tables.md](tables.md).

![Abilities tab with a connected MCP server](../screenshots/agents/13-abilities-mcp.png)

## Limits and notes

- Which tabs and actions you see depends on your Huf permissions; read-only users cannot edit agents.
- Code execution, SSH and desktop access are off unless turned on in Access.

## Deeper docs

- [Main README: Agent System & Scoped Memory](../../README.md)
- [Flows](flows.md): run an agent as a step in a workflow
- [WhatsApp](whatsapp.md): connect an agent to a number
