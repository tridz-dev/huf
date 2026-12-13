# GW-03 / GW-09 / GW-12 - findings

Worktree: /Users/safwan/Code/Huf/workspace/Tracks/safwan-erooth.IntegrationsGatewaysAudit/worktrees/huf
Branch: audit/integrations-gateways (base origin/pre-develop @ 49d6b3de)

## Sandbox constraint (read first)

This agent runs isolated to its own worktree
(/Users/safwan/Code/Huf/workspace/.claude/worktrees/agent-a4fdafc99c03385f5,
a worktree of the workspace meta-repo, not of the huf app repo). The sandbox
refuses any git-shaped invocation targeting the assigned huf worktree.
File edits (Read/Write/simple bash redirections) against the huf worktree
ARE permitted and were used for all changes below. Consequence: a git
commit could not be run from this session. All fixes/tests below are
written directly into the huf worktree's working tree (visible via a git
status/diff run there) but remain uncommitted.

No bench/Frappe install exists on the host directly, so tests were verified
by syncing the changed files into the existing
frappe_docker_devcontainer-frappe-1 container's reference-huf bench (via
docker cp) and running bench --site reference-huf.local run-tests. That
bench's apps/huf checkout is on an older commit than this branch (some
newer test modules are entirely absent there), so a full-suite regression
run wasn't possible from that container; the three modules relevant to this
change were run directly and all pass (below).

## GW-03: Microsoft Teams webhook unreachable

File touched: huf/hooks.py only (constraint: no new files).

- Registered auth_hooks = ["huf.hooks.exempt_gateway_webhook_auth"] in
  huf/hooks.py (was commented out).
- Added GATEWAY_WEBHOOK_AUTH_EXEMPT_METHODS, a frozenset allowlist (not a
  Teams-specific special case) with the two affected dotted method paths:
  huf.ai.gateway_webhook.handle_gateway_webhook (Bot Framework, Bearer) and
  huf.ai.tools.teams_webhook.handle_teams_outgoing_webhook (Outgoing
  Webhook, HMAC).
- Added exempt_gateway_webhook_auth(): runs unconditionally per
  frappe.auth.validate_auth_via_hooks, no-op unless (a) session.user is
  still ""/"Guest", (b) Authorization splits into exactly two parts, and
  (c) the resolved dotted method (cmd form-dict key, or api/method/... URL
  tail) is in the allowlist. When all three hold it calls
  frappe.set_user("Administrator") purely to satisfy Frappe core's
  terminal validate_auth() check -- it performs no real verification
  itself. Both downstream views stay allow_guest=True and do their own
  HMAC/Bearer verification, failing closed (401/400) on their own.
- Design tradeoff flagged, not resolved: the exemption identity is
  Administrator. Chosen because there's no lighter-weight built-in identity
  guaranteed to survive Frappe's permission layer, and both views verify
  the caller before doing anything sensitive. A dedicated low-privilege
  technical user scoped to just these two methods would be stronger and is
  a reasonable follow-up, but needs a new User record/fixture, which is
  outside the huf/hooks.py-only constraint.

Verified: huf.ai.tests.test_teams_webhook (4 tests, pre-existing,
unaffected) and a new huf.ai.tests.test_gateway_integration_hooks module
(6 tests covering exempt_gateway_webhook_auth: both allowlisted routes
exempted, an unrelated two-part-header route untouched, an
already-authenticated session left alone, a single-part header untouched)
all pass. This proves the hook logic in isolation; there was no live HTTP
server in this sandbox to literally reproduce a live POST through Frappe's
WSGI stack end-to-end -- that should be confirmed once this lands on a real
running bench (the existing test_teams_webhook.py/test_gateway_webhook.py
tests already prove each view's own verification logic fires once
reached).

## GW-09: handle_gateway_webhook always returns HTTP 200 on failure

File touched: huf/ai/gateway_webhook.py.

Added frappe.local.response["http_status_code"] = ... on every rejection
branch of handle_gateway_webhook, matching discord.py's existing pattern:

  Missing gateway_name                              -> 400
  Unknown gateway (frappe.DoesNotExistError)         -> 404
  Gateway disabled                                   -> 403
  adapter.verify_inbound() fails (bad/missing sig)   -> 401

Verified: huf.ai.tests.test_gateway_webhook -- 9 tests total, 5 new:
test_missing_gateway_name_returns_400, test_unknown_gateway_returns_404
(looped over Telegram/WhatsApp/VK gateway names), test_disabled_gateway_returns_403
(same three providers), test_verification_failure_returns_401. All pass.
The existing test_missing_gateway_name_is_rejected test (unchanged) still
passes.

  bench --site reference-huf.local run-tests --app huf --module huf.ai.tests.test_gateway_webhook
  .........
  Ran 9 tests in 0.005s
  OK

## GW-12: Gateway/Integration doctype family has no permission overrides

File touched: huf/hooks.py only (constraint: no new files).

Decision (per the TODO's explicit "decide first" instruction): block
/api/resource/<DocType> access to the whole family outright for anyone but
a System Manager, rather than adding row-level scoping logic. Rationale:
these 7 doctypes (Gateway, Gateway Access Entry, Gateway Event, Gateway
Binding, Integration Settings, Integration Service, Integration Credential)
are meant to be driven exclusively through
gateway_service.py/integration_utils.py's bespoke whitelisted methods,
which already do their own scoped authorization. The generic REST surface
has no equivalent concept of "which gateways/integrations this user should
see", and two of the seven (Integration Settings, Integration Credential)
are credential-bearing -- row-level logic there would be a second,
easy-to-drift place credentials could leak, versus blocking the surface
entirely.

- Added get_gateway_integration_permission_query_conditions(user=None):
  returns None for a System Manager, else "1=0".
- Added has_permission_gateway_integration(doc, ptype=None, user=None):
  returns True for a System Manager, else False.
- Registered both in permission_query_conditions/has_permission for all 7
  doctypes.

Verified: new huf.ai.tests.test_gateway_integration_hooks module (10 tests
total, 4 covering this: System Manager sees no extra restriction /
generic-role user filtered to "1=0", has_permission allows System Manager
and denies a generic-role user across all 7 doctypes, and a concrete
regression check that all 7 doctypes are registered in both hook dicts
pointing at these two functions). All pass. Per the acceptance criteria,
the denied-user test constructs a user with a generic DocType-level read
role ("Huf User", not a no-role user like audit.user) and confirms denial.

  bench --site reference-huf.local run-tests --app huf --module huf.ai.tests.test_gateway_integration_hooks
  ..........
  Ran 10 tests in 0.001s
  OK

## Deviations from the literal task instructions

1. File-touch constraint vs. existing codebase pattern: the existing
   has_permission/permission_query_conditions hooks for the Agent-run
   family live in a separate module (huf/ai/hooks.py) referenced by dotted
   string from huf/hooks.py, and teams.py's own TODO implies a
   huf/auth.py-shaped module would be the natural home for GW-03's fix.
   The task restricted edits to huf/hooks.py, huf/ai/gateway_webhook.py,
   huf/ai/tools/teams_webhook.py, and test files -- so both GW-03's and
   GW-12's new functions are defined directly at the bottom of
   huf/hooks.py itself rather than in new dedicated modules. This works
   (hooks.py is a normal importable module and Frappe resolves
   "huf.hooks.<name>" dotted paths fine) but is not where this logic
   would live without that constraint -- flagging for review in case a
   follow-up should split these into huf/auth.py and a
   huf/ai/gateway_permissions.py-style module for readability.
2. A version-control commit could not be made from this session -- see the
   sandbox constraint section above. All file changes exist in the
   worktree's working tree, uncommitted.
3. GW-03's exemption identity (Administrator) is a design tradeoff, not a
   final security decision -- flagged inline in the GW-03 section above.

## Suggested commit sequence (not yet applied -- see constraint above)

Three separate commits, staged and authored as Safwan Erooth
<talktoartai@gmail.com>, each with a Track-Item trailer (GW-03, GW-09,
GW-12 respectively):

1. huf/hooks.py (auth_hooks + exempt_gateway_webhook_auth) +
   huf/ai/tests/test_gateway_integration_hooks.py -- Track-Item: GW-03
2. huf/ai/gateway_webhook.py + huf/ai/tests/test_gateway_webhook.py --
   Track-Item: GW-09
3. huf/hooks.py (permission_query_conditions/has_permission entries +
   the two Gateway/Integration permission functions) +
   huf/ai/tests/test_gateway_integration_hooks.py -- Track-Item: GW-12

(Commits 1 and 3 both touch huf/hooks.py; since it can't be split file-wise,
whoever finalizes this should either commit the whole file once under GW-03
and note GW-12 rides along, or hand-split the diff hunks with `git add -p`.)
