# huf CLI

Runs Huf agents on Claude with your own Claude subscription login. `huf connect claude` keeps a small
connector running on your computer. It fetches your queued agent turns from the Huf site, runs the
local `claude` command, and sends the answer back. The site never sees your Claude login.

## Install

You need Python 3.9 or newer on macOS or Linux, and Claude Code. There are no other dependencies.

```sh
pipx install "git+https://github.com/tridz-dev/huf.git@cli-v0.1.0#subdirectory=cli"
claude auth login
```

To install from a checkout instead: `pipx install ./cli`.

## Set up the site

1. Create a Subscription Runtime with provider family **Claude**, transport **Your computer
   (connector)**, tenancy policy `owner_only` and yourself as the owner user.
2. Link it to an AI Provider in Subscription CLI mode, and pick that provider for the agent.
   Set the AI Model's **runtime model name** to a name Claude knows, such as `sonnet`.
3. Open the Agent in Desk and turn on **Allow on connected computers** (Permissions tab). It is off by
   default, and runs of the agent are refused while it is off. **Allow Chat** must be on as well.

## Commands

| Command | What it does |
|---|---|
| `huf login [--site URL]` | Sign in to a Huf site: approve a short code in the browser. |
| `huf connect claude [--site URL]` | Keep a connector running. Signs in first if needed. |
| `huf connect claude --at-login` | macOS: start the connector now and each time you log in. |
| `huf run <agent> --message TEXT` | Start a conversation and print the answer. |
| `huf message <conversation> <text>` | Continue a conversation. |
| `huf status` | Show the version, Claude's sign-in, the connector on this computer, whether it starts at login, and what the site sees. |
| `huf disconnect [--forget]` | Stop the connector; `--forget` also deletes the saved Huf sign-in. |
| `huf disconnect --at-login` | Stop the connector and no longer start it at login. |

Give `--site` or set `HUF_SITE` the first time. Later it can be left out while you are signed in to only
one site.

## Start at login (macOS)

`huf connect claude --at-login` installs a LaunchAgent for your user in `~/Library/LaunchAgents`, one per
site. Nothing is installed unless you ask for it. macOS then starts the connector when you log in, and again
if it crashes or ends because of an error that may pass, but at most once every 60 seconds. It does not
start it again after `huf disconnect`, or when you have to sign in first; `huf status` then says what to do.

The LaunchAgent holds the site address and the folder of the `claude` command, but no key. Proxy settings
from your shell are not copied, because they can hold a password. Run the command again after moving
Claude or reinstalling `huf`. The log is in `~/.local/state/huf`.

`huf disconnect --at-login` or `huf connect claude --no-at-login` turns it off. Do that before you uninstall
`huf`. On other systems, use your own service manager.

## What is sent to your computer

For each turn the site sends your message and, **only when the agent's switch is on and you have access
to the agent**:

- the agent's instructions,
- the instructions of its attached skills that are always included,
- text found for your message in the knowledge sources the agent always uses, limited to sources you
  may read.

The site checks the switch and your access again just before it builds this for every turn. If either
check fails, the run is refused and nothing is sent. The agent's tools are not available to Claude here.
Only your own runs reach your connector.

Your computer sends back the answer, token counts, error messages, the computer's name, the kind of
Claude sign-in, and the versions of Claude and of this package.

## Where copies are kept, and who sees them

- **Claude's session transcripts** are under `~/.claude/projects` (or in `CLAUDE_CONFIG_DIR`, if you set
  it). They hold the conversation, including the knowledge text sent with each message. Claude needs
  them to continue a conversation, so a conversation stays on the computer it started on.
- **Working folders**, one per conversation, are under `~/.local/share/huf/brains`. The instructions are
  in a private file there while a turn runs, and are deleted afterwards.
- **The Huf sign-in** is in `~/.config/huf/credentials.json`, and the connector's state in
  `~/.local/state/huf`. Both are readable only by you.

`huf disconnect --forget` removes only the Huf sign-in. It does not delete transcripts or working
folders, and it does not revoke the API key on the site. Turning the agent's switch off stops later
turns, but does not remove copies that are already on a computer.

Everything Claude reads, including the agent's instructions and knowledge, goes to Anthropic under
**your own Claude account and its terms**, not under an agreement between Anthropic and the Huf site's
owner. Turn the switch on only for agents whose content may be handled that way.

## Sign-in and API keys

Only a Claude subscription login is used. `ANTHROPIC_API_KEY` and similar variables in your shell are not
passed to Claude, and a Claude that is signed in with an API key is refused. Claude runs with every
built-in tool, slash command, MCP server and personal customization switched off.

## When something goes wrong

- Network trouble, a busy site (429) and site errors (5xx) are retried. The first connect gives up after
  about 5 minutes; a connector that was already connected keeps trying, waiting 1 to 30 seconds.
- A revoked key, a refusal by the site (401 or 403) or a Claude that is signed out stops the connector.
  It does not try again by itself.

| Exit code of `huf connect` | Meaning |
|---|---|
| 0 | Stopped by you, by `huf disconnect`, or replaced by a newer connector. |
| 1 | The site could not be reached, or the sign-in was not completed. Trying again may help. |
| 3 | You have to do something first, such as signing in again. |
