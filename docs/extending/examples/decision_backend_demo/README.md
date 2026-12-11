# Acme Decision demo app

A sample third-party app for Huf Decisions. It adds one made-up model, Acme
Judge, with its own backend, and two catalog-only entries that need no code.
The guide is [decision-backends.md](../../decision-backends.md).

Nothing here is installed. The tests in
`huf/ai/decision/tests/test_third_party_demo.py` put this folder on the import
path and make `frappe.get_hooks` answer from `acme_decision/hooks.py`.

| File | Purpose |
|---|---|
| `acme_decision/hooks.py` | `huf_decision_backends` and `huf_decision_catalog`. |
| `acme_decision/backends/acme.py` | `AcmeJudgeBackend`: judge and select over System One. |
| `acme_decision/catalog.py` | `entries()` for Acme Judge and `catalog_only_entries()` for two models that reuse built-in adapters. |

To use it as a starting point, copy `acme_decision/` into a real Frappe app,
rename it, and install the app on the site.
