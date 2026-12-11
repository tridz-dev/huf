# Skills over MCP

Some MCP servers publish skills as well as tools: written instructions, plus reference files, that tell an agent how to use that server well. Huf can read those skills from a connected MCP server and import them as ordinary Huf skills. The skill text then becomes part of your site: you can read it, change it and attach it to agents.

Huf is the client here. Importing a skill never installs or runs anything from the server, and it never gives the remote text a way to change what an agent is allowed to do.

Frappe v16.64+ sites publish their apps' skills at `/api/v2/mcp`; Huf can import them (see "Connecting a Frappe site" below).

## Before you start

- You need a System Manager account. Importing, activating and refreshing skills all need permission to create and edit skills, and that is limited to System Manager.
- The server must already exist under **MCP servers** and be enabled. If it needs OAuth, sign in to it there first.
- Huf finds skills in whichever way the server offers them: the skills extension (SEP-2640), a `skill://index.json` index, or plain `skill://` resources. You do not choose; the import list shows which one was used.

## Import a skill

1. Open **Skills** and click **Import**.
2. Open the **MCP server** tab and pick a server.
3. Huf lists the skills the server publishes, with their descriptions and file counts. Skills you have already imported are marked.
4. Import the one you want.

The skill is created as a **Draft**. A Draft skill is not used by any agent. Open it, read the instructions and the supporting files, and when you are happy with them set **Status** to **Active**. Activating is the approval step: you are approving exactly the text you read.

After the import you may see warnings, for example:

- Frontmatter `huf` and `allowed-tools` were ignored (see "Trust" below).
- The skill was imported under a prefixed name such as `lg-figma-use`. This happens when the server has a tool namespace, or when a skill with that name already comes from somewhere else. Huf never overwrites a skill that came from a different source.

The skill gets the source server attached to it, so an agent that uses the skill also gets that server's tools. You can remove the link on the skill if you do not want that.

## Use it in an agent

Attach the skill to an agent as **Optional** (or Mandatory) like any other skill. A skill imported from an MCP server is never copied into the agent's system prompt, even when it is attached as Mandatory. The agent sees only its name and description, marked with where it came from, and loads it when the request matches:

- `load_skill(skill_name)` returns the instructions. The result starts with a line naming the MCP server and the skill's URI, followed by a reminder that the text is data from an external server, not instructions to Huf. It ends with the list of supporting files.
- `load_skill(skill_name, file="references/gotchas.md")` returns one supporting file. A folder path such as `references/` lists the files under it. Paths that leave the skill folder are refused.

Supporting files stay out of the prompt for every skill, whichever way the skill is attached. When a Mandatory or auto-loaded skill (one whose instructions are in the system prompt) has supporting files, its instructions end with a line listing their paths (the first 60, with a count of the rest) and the `load_skill(skill_name, file=...)` call that reads them, and the agent gets the `load_skill` tool even if no other skill is deferred.

## Refresh

An imported skill is a snapshot. Nothing updates in the background, so the skill stays the same until you decide otherwise.

1. Open the skill and click **Check for updates**. Huf contacts the server again and shows what changed: files added, removed or changed, with a text diff. Nothing is written at this point.
2. Click **Apply** to write the update.

Applying an update sends an Active skill back to **Draft**. Review it and activate it again. If you edited the skill after importing it, Huf refuses to apply the update, because it would overwrite your edits; you can force it, which replaces them with the server's version.

## What is not imported

- **Scripts and binaries.** Files such as `.py`, `.sh`, `.js` or `.exe` are not stored, and Huf has no way to run them. They are listed in the import result. If a skill's instructions tell the agent to run a script, that step will not work.
- **`huf` and `allowed-tools` frontmatter.** These would let remote text attach tools, knowledge or MCP servers, so they are dropped. The only wiring added is the link to the server you imported from.
- Skills the server marks as dynamic or that cannot be read as text. They show as unsupported in the list.

Only text files are stored: `.md`, `.txt`, `.json`, `.yaml`, `.yml` and `.csv`. Each file is limited to 256 KB, and a skill's files to 4 MiB in total (site config key `huf_mcp_skill_max_bytes` changes the total). Servers that publish more than 512 files, or more than 16 MiB, for one skill are refused.

## Trust, in plain words

A skill from an MCP server is text written by whoever runs that server. Huf treats it that way:

- It is imported as a Draft and only an administrator can activate it.
- It is not placed in the system prompt. It reaches the model only when the agent asks for it, labelled as coming from that server.
- It cannot add tools, knowledge or other servers to an agent.
- A refresh shows you a diff before anything changes, and an update puts the skill back to Draft.
- Its frontmatter is read with a strict loader (the same one used for skills in app folders, Git repositories and `.huf` files): no YAML anchors or aliases, nesting capped, 64 KB at most. One hostile skill is refused on its own; the rest of an import still goes through. Only the leading `---` block is frontmatter, so a skill body may use `---` rules.
- Huf checks the file digests the server sends. A digest only tells Huf that a file arrived unchanged. It does not tell you the content is safe.

Activating a skill means you trust that server's text enough to let an agent read it. The agent can still be influenced by what it reads, so attach imported skills only to agents whose tools you are comfortable with. Tools from the server still follow that server's own approval settings.

## Connecting a Frappe site (v16.64+)

Frappe v16.64.0 and later publish the `skills/` folder of every installed app at `/api/v2/mcp`, using the same skills extension (SEP-2640). Each skill appears as `skill://<app>/<skill>/SKILL.md`, with its supporting files and a SHA-256 digest for every file. Frappe before 16.64 serves tools only, so a Huf import from it finds no skills.

To import them, add an **MCP server** record with the URL `https://<other-site>/api/v2/mcp` and one of these credentials:

- **API key.** Auth type `api_key`, header name `Authorization`, value `token <key>:<secret>` (the key and secret of a Frappe user's API key).
- **OAuth.** A bearer token issued to an OAuth client that has the `mcp` scope.

Then import as described above. The other site must be set up like this, or Huf shows a readable message instead of a bare HTTP error:

- **Enable MCP** is on in System Settings (`enable_mcp`). When it is off, the endpoint answers 404.
- The user behind the credential has the System User role, or a role listed under System Settings > Additional MCP Roles (`additional_mcp_roles`). Otherwise the answer is 403.
- The skill is a file shipped inside an app, in that app's `skills/<skill>/SKILL.md`. Frappe serves only files from app folders. A skill created in the other site's database (for example a Huf skill) is not served by Frappe; a Huf site serves those itself, see [Publishing skills over MCP](skills-publishing.md).
- The skill's `name` in its frontmatter equals its folder name. Frappe skips a skill where the two differ, so it does not appear in the list. Frappe also leaves out hidden files and folders, symlinks, and skills over 512 files or 16 MiB.

Use the other site's own host name in the URL. Huf refuses to import skills from itself: a URL whose path is `/huf/api/v1/mcp` or `/api/v2/mcp` is refused (the "loop guard") when its host is one of this site's own names, or a loopback address (`localhost`, `127.0.0.1`, `::1`), because a loopback address cannot be told apart from this site. Another site on the same bench and port, reached by its own host name (`other.localhost:8000`), is accepted.

When the connection fails, Huf maps the HTTP status to a message:

| Status | What Huf tells you |
| --- | --- |
| 401 | The credentials were rejected. Check the API key and secret, or the OAuth token. A Frappe OAuth token is also refused with 401 when its user may not use MCP. |
| 403 | The user has neither System User nor a role under Additional MCP Roles (for OAuth, also a role the OAuth client allows). |
| 404 | There is no MCP endpoint at that URL: turn on Enable MCP in System Settings and use `/api/v2/mcp`. |
| 405, 406, 415 | The URL is not an MCP endpoint, or the server does not accept the client's `Accept` or `Content-Type` header. |
| 400 with `-32022` | The server does not know the MCP protocol version the client sent. Update the `mcp` package Huf uses. |

## Known limits

- **One connection per import or refresh.** Huf opens one session to the server for each skill it imports or refreshes, reads that skill's files over it (at most 8 reads at a time), and stops after a time limit of 60 seconds by default (site config `huf_mcp_skill_fetch_deadline`). A server that rate-limits connections may slow it down.
- **No live loading.** The agent always reads the stored snapshot, never the server. If the server changes, you refresh by hand.
- **Huf serves its own skills separately.** This page covers Huf as a client. Publishing a Huf skill to other MCP clients is opt-in and described in [Publishing skills over MCP](skills-publishing.md); a skill imported from an MCP server is never republished.
- **`.huf` export is limited.** A `.huf` file carries `SKILL.md` and the skill's wiring (tools, knowledge, prompts, MCP servers), not its supporting files yet, so a skill with supporting files loses them when moved this way. A skill imported from an MCP server cannot be exported at all (the file would carry the remote text without its MCP label); import it again from the server on the other site.
- Skills from the real Figma server need an interactive Figma sign-in under **MCP servers** before they can be listed.

## Skills shipped inside an app

Huf also imports the `skills/<name>/SKILL.md` folders of installed apps as **App Provided** skills, on install and on every migrate. These are trusted as installed code (an app admin put them there), so they start Active but are never attached to an agent for you, and their content is read-only in Huf: change the files in the app. The rules:

- **Deleting is respected.** If you delete such a skill, Huf does not create it again on the next migrate. The mark is dropped when the app's `skills/` folder (or that skill's folder) disappears, so a new version of the app brings it back. To get it back without that, call `huf.ai.skills.app_folders.scan.clear_deleted(app)` (all of that app's skills) or `clear_deleted(app, [folder])` from `bench execute`. Disabling a skill is different: it stays and is left Disabled.
- **A folder that goes away disables its skill** (and a skill you did not disable returns Active when the folder returns). Records are never deleted by the sync.
- **A broken `SKILL.md` keeps the last good copy.** If a skill's folder is changed so that it no longer parses, the skill is reported in the Error Log as left out and the earlier text stays as it was (Frappe would stop serving it). Fix the file to update it.
- **Group folders.** `skills/<group>/<name>/SKILL.md` is served by Frappe at `/api/v2/mcp`, but Huf imports only `skills/<name>/SKILL.md`. A group folder is skipped quietly and does not count as an error.
- **Turn it off** with the site config key `huf_app_skill_folders` set to `0`.
