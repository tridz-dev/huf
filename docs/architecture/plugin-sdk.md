# HUF Plugin SDK: manifest spec (v1)

Every plugin ships one `huf-plugin.json` (Frappe apps: `<app>/huf/plugin.json`).
Machine-readable schema: `huf/ai/plugins/manifest.schema.json`. Reference
validator: `huf/ai/plugins/manifest.py`.

## Types

| type | shape |
|---|---|
| `skill` | `SKILL.md` + manifest |
| `integration_package` | declarative bundle (OpenAPI specs, auth profile templates, skills); zero Python, no function-path hooks |
| `frappe_app` | existing app contract (`hooks.py` huf_* + `huf/` seed dir) + manifest |

## Fields

Required: `manifest_version` (=1), `id` (reverse-dns slug, e.g. `com.acme.crm`),
`type`, `name`, `version` (semver).

Optional: `description`, `author`, `license`, `homepage`;
`huf_compat` / `frappe_compat` (range such as `>=1.0.0 <2.0.0`; pre-releases
sort before releases; `huf_compat` is checked against `huf.__version__`,
`frappe_compat` against `frappe.__version__`);
`depends_on` (`plugins` {id: range}, `frappe_apps[]`, `python_packages[]`
informational); `capabilities_required` (`capabilities[]` from
`huf.permissions.CAPABILITIES`, `network_origins[]`, `doctypes_read[]`,
`doctypes_write[]`, `secrets[]` labels); `provides` (`tools skills prompts
knowledge agents apps flows`, each a list of refs); `hooks` (`on_install`,
`on_uninstall`: declarative step ids; function paths only for `frappe_app`);
`signature` (reserved for the signing PR).

Unknown top-level keys produce warnings, not errors (forward compatibility).
`manifest_version` governs evolution.

## Validation and CLI

`validate(manifest)` returns structured issues `{level, code, path, message}`.
Errors fail validation; warnings do not (unless `--strict`).

```
bench --site X execute huf.ai.plugins.cli.validate --kwargs '{"path": "/path/to/plugin"}'
python -m huf.ai.plugins.cli <path> [--strict]
```

`huf.ai.plugins.cli.validate_manifest` is a whitelisted endpoint
(System Manager only) taking manifest JSON.

## Back-compat synthesis

With no manifest present, one is synthesised and reported with a
`synthesised` warning: from `SKILL.md` frontmatter (`skill`, id
`local.<name>`), or from a `huf/` seed dir (`frappe_app`, `provides` listing
the tools/agents/... files). Existing skills and apps therefore validate
without changes.
