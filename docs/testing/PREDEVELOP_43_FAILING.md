# pre-develop: 43 failing backend test modules

Source: CI run 48978622140 (`Backend Tests`, head `72b1d78ebad6`, the last completed pre-develop run when this was written), job `Backend · summary`. The shard jobs themselves are green because the runner records failures in `failing-modules.txt` and the summary job fails on a non-empty list. Reasons below come from the `test-output.log` artifact of each shard (`backend-test-results-shard-N`). Module list: 43 modules, one per row below. Each module was run once; flakiness was not measured.

Nothing here has been fixed. Effort is a rough guess (S under 1h, M half a day, L more).

## Correction to the working assumption

`frappe_whatsapp` IS installed in CI (the "Get frappe_whatsapp" step clones it at a pinned ref, `bench get-app`, and `install-app` runs on the site). So "missing WhatsApp Account DocType" is not the cause. The dominant causes are:

1. **A (18 modules)**: `Integration Settings.validate` rejects Gateway fixtures that lack credentials.
2. **B**: unique-key collisions on `WhatsApp Account` (`webhook_verify_token = 'verify-me'`, `phone_id = 5550001111 / 5550002222 / ...`).
3. **C**: subscription tests that mock `frappe` and then hit real `System Settings` / redis pickling.
4. Seven unrelated one-offs.

Whether each is "CI environment vs product/test bug" is stated per group. Unverified statements are marked UNKNOWN.

## Group A: Gateway fixtures lack required credentials (test/product contract drift)

Error (`huf/huf/doctype/integration_settings/integration_settings.py:75`, called from `validate` at line 28):
`frappe.exceptions.ValidationError: Missing required credentials: WhatsApp Business Account ID, Meta App ID` (gateway_test also lists Phone Number ID, Meta App Secret, Webhook Verify Token; test_wa_flows lists only Meta App ID).

Classification: not a CI issue. A validation rule requiring WABA ID and Meta App ID for WhatsApp Integration Settings/Gateways exists in product code; test fixtures that create WhatsApp gateways were not updated. (The disable-gateway-without-credentials patch uses the same rule, so it looks intentional. Which commit introduced the rule: UNKNOWN, not checked.)

Fix: add a shared test helper (e.g. `make_whatsapp_gateway(**overrides)` filling `waba_id`, `meta_app_id`, `app_secret`, `phone_number_id`, `webhook_verify_token` with unique values) and switch fixtures to it, or `flags.ignore_validate` where the test is not about credentials. Effort: M for the helper plus mechanical sweep; most files then become S each.

| Module | Failed tests (this run) |
|---|---|
| huf.ai.channels.tests.test_channel_conversation | 8/8 |
| huf.ai.channels.tests.test_commerce_orders | 5/8 |
| huf.ai.channels.tests.test_commerce_payments | 21/21 |
| huf.ai.channels.tests.test_handoff_core | 19/19 |
| huf.ai.channels.tests.test_run_as | 8/8 |
| huf.ai.channels.tests.test_wa_flows | 11/21 (only "Meta App ID" missing) |
| huf.ai.flow.tests.test_flow_handoff_node | 12/12 |
| huf.ai.flow.tests.test_gateway_event_forge | 6/6 |
| huf.ai.gateway_adapters.tests.test_gateway_connect_agent | 5/5 |
| huf.ai.gateway_adapters.tests.test_gateway_runas_user | 3/12 |
| huf.ai.gateway_adapters.tests.test_gateway_untracked_status_hook | 14/20 |
| huf.ai.gateway_adapters.tests.test_whatsapp_webhook_security | 6/6 |
| huf.ai.solutions.tests.test_message_log_solution | 9/9 |
| huf.ai.whatsapp.tests.test_whatsapp_message_log | 23/28 |
| huf.ai.whatsapp.tests.test_whatsapp_broadcast_lto | module fails at load (0 tests run) |
| huf.ai.whatsapp.tests.test_whatsapp_broadcast_e2e_scenarios | module fails at load (0 tests run) |
| huf.ai.whatsapp.tests.test_broadcast_s1_s12 | module fails at load (0 tests run) |
| huf.huf.doctype.gateway.test_gateway | 1/7 |

The three "fails at load" modules raise in `setUpModule`/class setup, so every test is lost; fixing the helper should recover them.

## Group B: Unique-key collisions on WhatsApp Account (fixture leakage), with A as the trigger

Errors: `MySQLdb.IntegrityError 1062 Duplicate entry 'verify-me' for key 'webhook_verify_token'` and `Duplicate entry '5550001111' / '5550002222' for key 'phone_id'`, raised as `UniqueValidationError('WhatsApp Account', ...)`.

Classification: test bug (fixtures hard-code the same token/phone id and do not clean up), not CI environment. Likely worsened by Group A: when a class setup fails on the Gateway validation, `tearDown` never removes the WhatsApp Account that was already inserted, and later tests collide. This causal link is a hypothesis (each of these modules also shows a few Group A errors, consistent with it), not proven. Likely also depends on the DB being shared across modules on one site (each shard runs its modules sequentially against one `test_site`).

Fix: generate unique token/phone id per fixture (the helper above), clean up in `addCleanup`/`tearDownClass`, then re-run to see what remains. Effort: M together with A.

| Module | Failed tests | Dup-key errors |
|---|---|---|
| huf.ai.flow.tests.test_flow_whatsapp_gateway_trigger | 17/17 | phone_id 5550001111 |
| huf.ai.whatsapp.tests.test_whatsapp_fake_graph | 66/66 | verify-me |
| huf.ai.whatsapp.tests.test_whatsapp_inbound_detail | 16/16 | phone_id 5550002222 |
| huf.ai.whatsapp.tests.test_whatsapp_reply_pipeline | 73/73 | verify-me (plus A) |
| huf.ai.whatsapp.tests.test_whatsapp_multi_gateway_isolation | 6/6 | phone_id 5550001111 |
| huf.ai.whatsapp.tests.test_whatsapp_connector_modes | 6/13 (7 skipped) | phone_id 5550001111 |
| huf.ai.whatsapp.tests.test_whatsapp_token_check | 21/21 | verify-me |
| huf.ai.whatsapp.tests.test_whatsapp_e2e_agent | 19/19 | verify-me (plus A) |
| huf.ai.whatsapp.tests.test_whatsapp_full_stack | 28/31 (3 skipped) | both |
| huf.ai.whatsapp.tests.test_whatsapp_template_lifecycle | 44/44 | verify-me |

## Group C: Subscription tests (mocking `frappe` badly; test bug, probably exposed by the CI frappe version)

Classification: test bugs. CI environment plays a part only in that the newer frappe in CI reads `System Settings` through `frappe.client_cache` (pickles the value into redis) and `frappe.get_doc` is mocked. The frappe version difference vs local runs is UNKNOWN (not checked).

Fix: patch narrowly (patch the module-local names the code under test uses, return plain objects/`frappe._dict`, patch `frappe.client_cache`/`get_system_settings`), and make `get_doc` fakes accept `(doctype, name=None, *a, **k)`. Effort: M for the whole group (shared fixture in `huf/ai/tests/subscription/`), S each afterwards.

| Module | Failure |
|---|---|
| subscription.test_auth_service | 10/18 errors: `RecursionError` while a MagicMock `frappe.db.get_value` result is used as Meta filters; 2 `PicklingError: Can't pickle local object _fake_challenge_doc.<locals>.<lambda>` |
| subscription.test_auth_sweeper | `PicklingError` (same lambda) and `AssertionError: unexpected doctype Custom DocPerm` (fake `get_doc` too strict) |
| subscription.test_conversation_run_lifecycle | `fake_get_doc() takes 1 positional argument but 2 were given` |
| subscription.test_executor_hardening | 8/11 errors, `PicklingError: Can't pickle MagicMock`, plus `RuntimeError: boom: secret_key=abc123` (an intentional exception, may just be log noise) |
| subscription.test_executor_passthrough | 4/15: `PicklingError` via `get_system_settings -> client_cache.get_doc`; one `AttributeError: 'str' object has no attribute 'agent'` (separate, UNKNOWN) |
| subscription.test_fork_binding_wiring | `Unexpected frappe.get_doc call: ('System Settings', 'System Settings')` |
| subscription.test_resume_and_ordering | 2/9 errors, `PicklingError: MagicMock` |
| subscription.test_security | 1 failure: asserts that an error list from test_executor_passthrough is empty (cross-module dependency) and `PicklingError` |
| subscription.test_subscription_api | `unexpected get_doc('System Settings')` x2 |
| huf.ai.tests.test_run_provider_dead_code_fix | `PicklingError: Can't pickle class AIProvider: not the same object` (class reloaded or patched, then pickled by client_cache) |

Note: `test_security` imports/re-runs classes from `test_executor_passthrough`, so it will likely turn green with that module. Not verified.

## Group D: One-off failures

| Module | Failure | Class | Fix | Effort |
|---|---|---|---|---|
| huf.ai.evals.tests.test_sandbox | `test_every_registered_tool_is_classified`: jira_*, linear_*, clickup_*, trello_* ... tools are registered but not classified | Product/test gap (new integration tools added without classification) | Classify the new tools in `_registry.py` / `flow/testrun/effects.py` (the assertion message says exactly this) | S |
| huf.ai.knowledge.tests.test_problems_api | `{'total':2,'indexed':1,'pending':0,'failed':1,'skipped':0} != {... no 'skipped'}`: API now returns a `skipped` key | Stale test | Add `skipped: 0` to expected | S |
| huf.ai.tests.test_queued_run_conversation_conflict | 2 failures: title generation returns `'hello'` instead of the generated/renamed title | UNKNOWN: either a real regression in conversation title save-path or a mock out of date. Needs reading `_generate_title` | Investigate first | M |
| huf.ai.tests.test_streaming_salvage | 5/5: first chunk is `{'type': 'error', 'error': 'The request could not be completed...'}` instead of `run_started`, so the stream errors out before starting | UNKNOWN: probably an exception swallowed in the stream setup (could be a Group C style mock issue) | Print the swallowed exception, then decide | M |
| huf.ai.tests.test_message_audit_step2 | `test_duplicate_conversation_index_is_rejected`: `UniqueValidationError not raised` | Likely CI/site issue: the unique index from the MA-11 patch is missing on the CI site (`install-app`/`new-site` does not run patches), or the patch is not applied on fresh installs. Which one is UNKNOWN | Check whether the index is in the DocType JSON (then fresh sites get it) or only in a patch | S to M |

## Environment vs real bug, summary

| Group | Modules | Verdict |
|---|---|---|
| A | 18 | Test/product contract drift; not environment |
| B | 10 | Test fixture bug (leakage), A is a probable trigger |
| C | 10 | Test mocking bug; frappe version in CI is a contributing factor |
| D | 5 (sandbox, problems_api, queued_run, streaming_salvage, message_audit_step2) | mixed, see table; one possible fresh-site/patch gap |

Total: 18 + 10 + 10 + 5 = 43.

## Recommended order

1. **Group A helper**: one shared `make_whatsapp_gateway` test helper with unique, valid credentials. Biggest win, unblocks B diagnosis (about 18 modules).
2. **Group B**: unique token/phone ids plus cleanup, then re-run to see which of the 10 modules remain.
3. **Group D quick ones**: test_sandbox, test_problems_api (both S).
4. **test_message_audit_step2**: check whether the unique index exists on a fresh site (it could be a real migration gap).
5. **Group C**: shared subscription fixture; do `test_executor_passthrough` first (test_security depends on it).
6. **test_queued_run_conversation_conflict and test_streaming_salvage**: investigate; may be real product bugs.

After each step, re-run only the affected shard modules locally with `bench --site <site> run-tests --app huf --module <module>` and then confirm in CI that `Backend · summary` lists fewer modules.
