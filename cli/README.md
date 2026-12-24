# huf CLI

Runs Huf agents on Claude with your own Claude subscription login. `huf connect claude` keeps a small
connector running on your computer. It fetches your queued agent turns from the Huf site, runs the
local `claude` command, and sends the answer back. The site never sees your Claude login, and an
Anthropic API key in your shell is never used.

## Set up

1. Install Claude Code and sign in: `claude auth login`.
2. Install this package: `pipx install ./cli` (Python 3.9 or newer, no other dependencies).
3. On the Huf site, create a Subscription Runtime with provider family **Claude** and transport
   **Your computer (connector)**, link it to an AI Provider in Subscription CLI mode, and pick that
   provider for the agent.
4. Run `huf connect claude --site https://your-site` and approve the sign-in in the browser.

## Commands

| Command | What it does |
|---|---|
| `huf connect claude [--site URL]` | Keep a connector running. Signs in first if needed. |
| `huf run <agent> --message TEXT` | Start a conversation and print the answer. |
| `huf message <conversation> <text>` | Continue a conversation. |
| `huf status` | Show the sign-in, the connector and the local Claude login. |
| `huf disconnect [--forget]` | Stop the connector; `--forget` also deletes the saved Huf sign-in. |

## Good to know

- Only your own runs reach your connector. A new connector replaces your previous one.
- The agent's instructions and the knowledge it uses are sent to your computer for each turn.
- Claude runs with every built-in tool, MCP server and personal customization switched off.
- A conversation stays on the computer it started on, because Claude keeps its session there
  (`~/.local/share/huf/brains`).
- The Huf sign-in is stored in `~/.config/huf/credentials.json`, readable only by you.
