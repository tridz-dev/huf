# Step 4: Verify and hand off

> Part of the huf-app-builder skill: read `SKILL.md` first (it routes you here); this file holds detail that SKILL.md only summarizes.

Read when Execute is finished and you are about to verify or summarize. Use the section for the target you built.

### Target 1

1. **Confirm sync** — Verify the app manifest synced and appears in the HUF App list.
1a. **Check the seed files (after writing seeds, before sync)** — run `scripts/validate_agent_seed.py --huf-repo <huf checkout> <myapp>/huf` (read-only; stdlib only). Without `--huf-repo` only the secret, link and access checks run and the script says so. Fix every `ERROR`; surface `WARN` lines (e.g. `allow_guest`, unresolved model placeholders) to the owner.
1b. **Icon guard** — if the app ships workspaces, sidebars, DocTypes, reports or desktop icons, follow `references/app-icons.md`. List the sidebar's icons; if any repeat or any is the default, fix before finishing. Run `scripts/check_icons.py` on the sidebar/workspace/DocType JSON.
2. **Test the agent** — Run one test turn with the agent (via the chat interface or API call). Confirm it responds correctly.
2a. **If a Flow is part of the plan** — before saving it, run `scripts/validate_flow_examples.py --huf-repo <huf checkout> <flow.json>` (needs `pip install jsonschema` in a clean venv; do not install pip's `frappe` package, it breaks the script; indicative: verify against the target build, `graph_ir.schema.json` and `validate_flow`, at build time); then follow `references/flows-authoring.md` (save as Draft, validate in publish mode, TEST run, ask the owner before publish or any real run). Never put secrets in a flow.
2b. **If a Gateway/flow was set up** — check gateway health (see `references/whatsapp-gateway.md`), dry-run each Flow Definition with a sample event, then do a live check following `references/testing-and-pitfalls.md` (fake graph, then `tools/wa_live_smoke.py` on an isolated site). Confirm exactly one reply per inbound event.
3. **Summarize what was created**:
   - App ID and delivery method
   - List of seeded DocTypes and their IDs
   - Whether knowledge was seeded (and from what source), or left empty for the installer to add
   - Where the seed files are located
   - Link to the app in the HUF dashboard (if SPA tile) or portal/desk (if those methods)

### Target 2

1. **Verify API connectivity** — Perform two sequential tests:
   - **Step 1: Router connectivity** — Call `GET /huf/api/v1/ping` (no authentication required, `requires_auth=False`). A successful response means the API endpoint is reachable. This does NOT validate the API key.
   - **Step 2: Key authentication** — Call `GET /huf/api/v1/me` with the `X-Huf-Api-Key` header set to `$HUF_API_KEY`. A successful response (with `auth_type: api_key`) proves the key authenticates; it does not list scopes. Only this call is a real key test. If `/me` reports `auth_type: session` or a `401` appears, the key was not accepted (bad keys fall through to session auth).
2. **Summarize what was created**:
   - Technology stack and framework used
   - Where the client code lives
   - Which API scopes the key has
   - Environment variable setup (HUF_API_KEY from .env)
   - Next steps for deployment or integration
