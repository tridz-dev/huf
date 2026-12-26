# Declarative config: plan, apply, bundles and revisions

`POST /huf/api/v1/config/plan` and `POST /huf/api/v1/config/apply` take manifests (`apiVersion: huf.dev/v1`, a `kind`, `metadata.name`, a `spec`) as JSON or YAML. The server compares them with what is live, shows the difference, and applies it. Both calls need the `config:apply` scope, and every write runs with the caller's own permissions. Code: `huf/api/v1/config/`.

## Plan, then apply

| Call | What it does |
|---|---|
| `plan` | Reads live state and returns one item per resource: `create`, `update`, `noop`, `delete`, `unlink` or `error`, with the field-level changes. It writes nothing and returns a `plan_id`. |
| `apply` with manifests | Plans, then writes. `dry_run` stops after the plan. `atomic` rolls every write back if any one fails. |
| `apply` with `plan_id` | Applies the plan you reviewed. If live state moved since (someone edited a resource, or the bundle got a new revision) it stops with `409 plan_stale` and writes nothing. Plan again to see the new diff. |

A `plan_id` is a hash of the manifests, the options, the bundle's current revision and the state of each resource when it was planned. The server keeps the request for an hour, for the user who planned. An unknown or expired id is `404 plan_not_found`. A `plan_id` replaces the request body: do not send manifests with it.

Re-applying the same manifests is all `noop`. A secret is never part of the plan output.

## Bundles

A bundle is a named set of resources applied together, such as `team/prod` (one to three parts of letters, digits, `.`, `_`, `-`, separated by `/`; a part may not be `revisions`). Name it with `bundle` on the request or `metadata.bundle` on every manifest.

- The ledger (`Huf Config Resource`) records the bundle of each resource. A resource that is already live and unchanged is adopted into the bundle on the next apply.
- `prune: true` plans a `delete` for every resource recorded under the bundle that the request no longer lists. It never touches other bundles or resources applied without a bundle. Prune runs after all other writes, and is skipped if anything failed.
- A kind that reaches a third party (`external`, for example a template submitted to Meta) is only unlinked by prune: the live copy stays and the bundle stops managing it. `prune_external: true` deletes it too.
- `expected_revision` makes the apply refuse with `409 revision_conflict` unless the bundle is at that revision, so two automations cannot overwrite each other.
- Applies on the same bundle are serialized (`409 bundle_busy` if the wait runs out).

## Revisions and rollback

A successful apply on a bundle writes a `Huf Config Revision` (bundle, number, `source_ref`, who, when, summary, and the manifests that were applied). A revision is written when something changed, when `source_ref` differs from the latest revision's, and on the first apply. An apply that changes nothing from the same source adds none.

| Call | Returns |
|---|---|
| `GET /config/bundles` | Every bundle with its current revision |
| `GET /config/bundles/{bundle}` | The current revision and the resources recorded under the bundle |
| `GET /config/bundles/{bundle}/revisions` | The history, newest first (`limit`, `offset`) |
| `GET /config/bundles/{bundle}/revisions/{n}` | One revision with its manifests |

To roll back, apply revision n's manifests again. That creates a new revision. Only fields a manifest lists are managed, so a field the older manifests never mentioned is not reset.

## Kinds, order and permissions

`GET /config/kinds` lists every kind with its DocType, apply order, whether it is external, and a JSON Schema for validating a manifest offline.

Writes run in this order: local kinds in dependency order, then external kinds, then prune deletes in reverse order. An external item runs only when every local item succeeded. Its result is `submitted` with an `operation_id` when the third party finishes later.

A kind is an `Applier` subclass (`appliers/`). To add one, register it in `appliers/__init__.py`. Its `check_permission(action, manifest, doc)` decides whether the caller may `create`, `read`, `write` or `delete`; the default is the DocType's Frappe permission. A kind that writes through a service layer with its own gate overrides it, and the engine still never uses `ignore_permissions` on the resource. The ledger and revision rows are the engine's own bookkeeping and are written after that check has passed.

## Secret references

A manifest never carries a credential. Where a kind takes a `secretRef` (today `McpServer`, `spec.auth.secretRef`), it is one of:

- `huf_<name>`: a key in the site config, set once by the operator and reusable.
- `stash://<credentials_ref>`: a one-use stash made by the same user with `huf.ai.secrets.stash_secret` (30 minutes). A stash with several values needs `stash://<credentials_ref>#<field>`. This is how a CI job or a CLI hands over a credential without a site-config edit.

Plan only checks the reference and shows `<from stash>`; it never consumes it and the value is never in any response, ledger row or revision. Apply consumes the stash inside the apply's savepoint, so a failed `atomic` apply gives it back. Refusals carry a code: `secret_ref_unknown`, `secret_ref_forbidden` (someone else's stash), `secret_ref_consumed`, `secret_ref_expired`, `secret_ref_field_required`, `secret_ref_field_missing`.

After a stash has been delivered, applying the same manifests is `noop`, and changing another field updates the resource without asking for the secret again. Leaving `auth` out also keeps the stored secret. Send a new stash reference to rotate it. The ledger keeps a fingerprint of the delivered reference (`secret_hash`), not the reference or the value.

Stashing is limited to 20 per user per hour. An operator can raise it in site config: `huf_secret_stash_rate_limit_per_hour` for everyone, or `huf_secret_stash_user_rate_limits` (`{"user@example.com": 500}`) for one user, such as an integration user that stashes one credential per managed channel.

## Retries

`apply` honours `Idempotency-Key` (see `api-idempotency.md`).
