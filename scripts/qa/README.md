# QA site on the remote test server

One command builds a disposable Huf site on the rts server with real LLM keys and the QA agents:

    scripts/qa/rts_qa_site.sh SLUG --providers Google,Anthropic,OpenAI [--branch B]

It syncs the branch (commit first), pushes `huf-ai.env` (never printed), creates bench `r-SLUG` with
site `r-SLUG.localhost`, links this checkout as `apps/huf`, installs it, seeds providers and agents
(`qa-prompt`, `qa-tables`, `qa-tools`, `qa-knowledge`; extra providers get `-anthropic` / `-openai`
copies), creates an Administrator API token and a known admin password, and starts gunicorn with
working `/assets`. Connection details land in `~/rts/runs/RUN/qa-site.json` on the remote and the API
token in `~/rts/secrets/RUN/qa-api.env`. Reach it with `rts tunnel RUN <svc>` or an ssh `-L` to the web port.

`frappe_whatsapp` (pinned to the CI ref, provides the `WhatsApp Account` DocType that ~25 test modules need)
is installed by default; pass `--without-whatsapp` to skip it. `--with-whatsapp` is still accepted (no-op).

Clean leftovers (runs, conversations, approvals, ToDos, QA Items rows) between passes:

    scripts/qa/rts_qa_site.sh SLUG --branch B --reset

Tear down: `rts destroy RUN --yes` (or `rts reap`).

## Why not `rts bench up RUN BENCH --apps huf`
`rts bench up` runs `fbench new-site BENCH SITE --apps huf`, but `huf` is not one of the master apps
(it is a workspace repo), so the install fails until `fbench link-app BENCH <repo>` has run. The rts
client lives in `~/.agents/skills/remote-test-server` (not a git repo we own), so the fix is in
`remote_qa_up.sh`: create the site without `--apps`, `link-app`, then `bench install-app huf`.

## Why gunicorn returned 404 on /assets
`frappe.app:application` only serves `/assets` and `/files` when started by `bench serve`.
`static_wsgi.py` wraps the same app with Frappe's static middleware; `remote_qa_up.sh` copies it into
`sites/` and points the Procfile web line at `static_wsgi:application`. Manual recipe on any
fbench bench: copy `static_wsgi.py` to `<bench>/sites/`, replace `frappe.app:application` with
`static_wsgi:application` in `<bench>/Procfile`, then `fbench stop B; fbench start B`.
