# Publishing skills over MCP

Huf can serve some of its skills to other agents through its MCP endpoint, `POST /huf/api/v1/mcp`, using the Agent Skills extension of MCP (SEP-2640). A connected client lists your skills, reads their `SKILL.md` and supporting files, and checks every file against a SHA-256 digest before using it.

Publishing is opt-in at every level: the site, the skill and the client. Nothing is served until you turn all three on.

## Turn it on

1. **Site.** Set `huf_mcp_publish_skills` to `1` in the site config (`bench --site <site> set-config huf_mcp_publish_skills 1`). It is off by default and separate from `huf_mcp_published_capabilities`, which controls the tools. Either flag, or both, may be on. With only the skills flag on, the endpoint declares the skills extension but no tools, and `tools/list` and `tools/call` answer "method not found".
2. **Credential.** The client connects with a Huf API key (`X-Huf-Api-Key`) or an OAuth token. Browser sessions are refused. The credential needs the `mcp:read` **and** `skills:read` scopes. An OAuth token with the full `all` scope counts as holding both. A key stops working as soon as the user it belongs to is disabled.
3. **Skill.** On each skill you want to serve, tick **Publish over MCP** and add the client (the API key or OAuth client) under **Published clients**. A skill with an empty client list is served to nobody. Publishing a skill never grants a client anything it was not already allowed: the user behind the credential also needs read permission on the Skill (System Manager only, unless you widen it in the Role Permission Manager).

## Which skills are visible

A skill is listed, and can be read, only when all of these hold. Each one is checked again on every request, not just when the skill is saved.

- The site flag is on and the credential has both scopes.
- Status is **Active**. Draft, Error and Disabled skills are never served, not even to a System Manager.
- **Publish over MCP** is ticked.
- The skill was not imported from an MCP server. See below.
- The skill passes the publishing rules: a valid name, a description, valid metadata, no supporting files that were skipped when the app folder was scanned, and at most 512 files in all, SKILL.md included (so 511 supporting files) and 16 MiB. A skill over those limits is refused when you try to publish it, with the reason.
- If the skill was converted from an MCP import, a System Manager has confirmed publishing it and its instructions differ from the imported text. Differences in case, spacing, blank lines, indentation, zero-width characters and a leading byte-order mark do not count.
- The calling client is listed under **Published clients**.
- The user behind the credential can read the Skill.
- No other published skill has the same name. If two do, neither is served and the reason is logged.

A skill that is not visible gets the same error as one that does not exist (`-32602 "Unknown skill resource"`), so its existence is not revealed.

### Who may publish

Anyone who can write a Skill can turn on **Publish over MCP** for a skill whose source type is Local or App Provided. A skill whose text came from elsewhere (source type Git or Common Destination) needs a System Manager to turn publishing on, as does a skill converted from an MCP import.

### Imported MCP skills are never republished

A skill imported from an MCP server cannot be published, and there is no switch to override that. Serving remote text under your own site's name would lend it your site's authority. If you want to publish something that started as an import, convert it to a local skill, rewrite its instructions, then have a System Manager confirm it. Huf refuses the publish while the instructions are still the imported text.

## What a client sees

URIs live in one namespace per site, `skill://huf-site/`:

| URI | What it is |
| --- | --- |
| `skill://huf-site/<name>/SKILL.md` | The skill's instructions, with frontmatter built from the record (name, description, license, compatibility, allowed-tools, metadata). |
| `skill://huf-site/<name>/<path>` | A supporting file. Paths are percent-encoded, so `my notes.md` is `my%20notes.md`. |
| `skill://huf-site/<name>` | The skill's directory (for `resources/directory/read`). |

`<name>` is the skill name with underscores written as hyphens (`code_review` is `code-review`). Nothing about where the skill came from (source URL, app, digests, flags) is written into `SKILL.md`.

Methods supported, on protocol versions 2025-11-25 and 2025-06-18 (the version the client asks for is echoed when supported):

- `skills/list`: 50 skills per page, sorted by URI, with an opaque `nextCursor`. Each entry has `uri`, `frontmatter` and the complete `resources` list (`uri`, `digest`, `size`), SKILL.md included. An entry is never split across pages.
- `skills/get`: one entry, for a `SKILL.md` URI.
- `resources/read`: the text of one file.
- `resources/directory/read`: the children of a skill directory, or of `skill://huf-site` for the skills themselves.
- `resources/list`: always empty. Use `skills/list`.

Digests are `sha256:<hex>` over the exact UTF-8 bytes `resources/read` returns, and `size` is that byte length. A malformed URI, including a percent escape that is not valid UTF-8 (`%FF`), answers `-32602` like any other unknown resource. Skills over 512 files (SKILL.md included) or 16 MiB are not served. Results carry no `ttlMs` or `cacheScope` (those exist only in newer protocol versions).

Each list and read, directory reads included, is written to the `huf.mcp_capabilities` audit log as `skills_list` or `skill_read`, with counts and URIs but never file content. A published skill that cannot be served is written once per saved version per hour as `skill_skipped`, with the reason, not once per request. A refused request (unknown or hidden skill, malformed URI or cursor, missing scope or client, no API key or token) is written as `deny` with the method, the JSON-RPC code, a reason code (`unknown_or_invisible`, `no_client`, `invalid_uri`, `bad_cursor`, `not_skill_md`, `unknown_directory`, `scope_missing`, `session_refused`, `skills_disabled`) and the requested URI cut to 200 characters. The answer to the caller stays the same for an unknown and a hidden skill, so probing reveals nothing, but the log tells them apart.

## Frappe also serves skills

From Frappe 16.64, Frappe's own MCP endpoint (`/api/v2/mcp`) serves the `skills/` folders of installed apps under `skill://<app>/...`. Huf's endpoint is separate and serves only skills from Huf's database, under `skill://huf-site/`.

A client connected to both endpoints may see the same skill twice under two different URIs. To avoid that, skills scanned from an app's `skills/` folder start with **Publish over MCP** off, so Frappe serves them and Huf does not. MCP clients keep each server's skills in a separate namespace, so the two lists do not collide.

The other direction, a Huf site importing skills that another Frappe 16.64+ site serves, is described in [Skills over MCP](skills-over-mcp.md). Huf refuses to import from either of its own endpoints, so a site cannot re-import what it publishes. Another Huf site can import your published skills; they arrive as Drafts and cannot be published again from there.

## Trust model

Importing text from an MCP server is guarded by the System Manager confirmation, because the text comparison only catches an unedited copy (differences of case, spacing, blank lines, indentation, zero-width characters or a byte-order mark do not count as edits). A user who can write Skills can still copy MCP text, change it in a real way and publish it as a Local skill; Huf accepts that as a decision and does not try to detect it.

## Limits

- Huf's endpoint speaks the 2025-11-25 and 2025-06-18 revisions. `initialize` answers with the revision the client asked for when it is one of these, and with 2025-11-25 otherwise (earlier versions of the tools endpoint always answered 2025-06-18). A client that speaks only 2026-07-28 and later needs `server/discover`, which is not provided yet.
- Anyone holding a credential that passes every check above can read the published skill's instructions, author and files. Publish only text you are happy to share with that client.
