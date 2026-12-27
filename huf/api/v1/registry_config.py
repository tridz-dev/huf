"""Config bundle and kind discovery routes (declarative config v2), appended to `registry.ROUTES`.

The revision routes come before the bundle route: a bundle name may contain `/`, so
`/config/bundles/{bundle:path}` would also match their paths.
"""


def build_config_routes(Route, _ep, _ep_no_params) -> tuple:
	return (
		Route(
			"GET", "/config/kinds", "listConfigKinds",
			"List config manifest kinds with their JSON Schema",
			"huf.api.v1.config.handlers:handle_kinds",
			scope="config:apply", tags=("config",), response_schema="ConfigKindList",
		),
		Route(
			"GET", "/config/bundles", "listConfigBundles",
			"List config bundles with their current revision",
			"huf.api.v1.config.handlers:handle_list_bundles",
			scope="config:apply", tags=("config",), response_schema="ConfigBundleList",
		),
		Route(
			"GET", "/config/bundles/{bundle:path}/revisions/{revision}", "getConfigRevision",
			"Get one bundle revision with the manifests that were applied",
			"huf.api.v1.config.handlers:handle_get_revision",
			scope="config:apply", tags=("config",), response_schema="ConfigRevision",
		),
		Route(
			"GET", "/config/bundles/{bundle:path}/revisions", "listConfigRevisions",
			"List a bundle's revisions, newest first",
			"huf.api.v1.config.handlers:handle_list_revisions",
			scope="config:apply", tags=("config",), query_params=("limit", "offset"),
			response_schema="ConfigRevisionList",
		),
		Route(
			"GET", "/config/bundles/{bundle:path}", "getConfigBundle",
			"Get a bundle's current revision and the resources recorded under it",
			"huf.api.v1.config.handlers:handle_get_bundle",
			scope="config:apply", tags=("config",), response_schema="ConfigBundle",
		),
	)
