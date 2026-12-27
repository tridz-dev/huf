"""OpenAPI component schemas for declarative config (plan, apply, bundles, revisions, kinds)."""

CONFIG_SCHEMAS: dict[str, dict] = {
	"ConfigManifestRequest": {
		"type": "object",
		"description": (
			"Provide one of manifests (list), manifest (object), yaml (string) or plan_id (apply only). "
			"A manifest may name its bundle in metadata.bundle."
		),
		"properties": {
			"manifests": {"type": "array", "items": {"type": "object", "additionalProperties": True}},
			"manifest": {"type": "object", "additionalProperties": True},
			"yaml": {"type": "string"},
			"plan_id": {"type": "string", "description": "A plan_id from POST /config/plan. Applies that reviewed plan; 409 plan_stale if live state moved."},
			"dry_run": {"type": "boolean"},
			"atomic": {"type": "boolean"},
			"bundle": {"type": "string", "description": "Name of the bundle these manifests belong to, such as team/prod."},
			"prune": {"type": "boolean", "description": "Delete resources recorded under the bundle that this request no longer lists."},
			"prune_external": {"type": "boolean", "description": "With prune, also delete resources that live at a third party. Without it they are only unlinked."},
			"source_ref": {"type": "string", "description": "Where the manifests came from, such as a Git commit. Stored on the revision."},
			"expected_revision": {"type": "integer", "description": "Refuse with 409 revision_conflict unless the bundle is at this revision."},
			"takeover": {"type": "boolean", "description": "Move resources that another bundle owns into this bundle. Without it such an item is an owned_by_other_bundle error."},
		},
	},
	"ConfigPlan": {
		"type": "object",
		"properties": {
			"plan_id": {"type": "string"},
			"ok": {"type": "boolean"},
			"dry_run": {"type": "boolean"},
			"bundle": {"type": ["string", "null"]},
			"revision": {"type": "integer", "description": "The bundle's current revision (0 when none)."},
			"summary": {"type": "object", "additionalProperties": {"type": "integer"}},
			"items": {"type": "array", "items": {"type": "object", "additionalProperties": True}},
		},
		"additionalProperties": True,
	},
	"ConfigApplyResult": {
		"type": "object",
		"properties": {
			"plan_id": {"type": "string"},
			"ok": {"type": "boolean"},
			"applied": {"type": "boolean"},
			"atomic": {"type": "boolean"},
			"bundle": {"type": ["string", "null"]},
			"revision": {"type": "integer"},
			"revision_created": {"type": "boolean"},
			"summary": {"type": "object", "additionalProperties": {"type": "integer"}},
			"items": {"type": "array", "items": {"type": "object", "additionalProperties": True}},
		},
		"additionalProperties": True,
	},
	"ConfigKindList": {"type": "object", "properties": {"kinds": {"type": "array", "items": {"type": "object", "additionalProperties": True}}}},
	"ConfigBundleList": {"type": "object", "properties": {"bundles": {"type": "array", "items": {"type": "object", "additionalProperties": True}}}},
	"ConfigBundle": {"type": "object", "additionalProperties": True},
	"ConfigRevisionList": {"type": "object", "properties": {"bundle": {"type": "string"}, "revisions": {"type": "array", "items": {"type": "object", "additionalProperties": True}}}},
	"ConfigRevision": {"type": "object", "additionalProperties": True},
}
