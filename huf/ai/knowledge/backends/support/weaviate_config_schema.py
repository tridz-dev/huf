"""Advanced-configuration field schema for the Weaviate backend."""

from typing import Any

# 0.5 scored 12/24 paraphrase top-1 on the hybrid eval; 0.7 to 0.9 scored 21-22/24 (vector-only 22/24).
DEFAULT_HYBRID_ALPHA = 0.75


def advanced_config_schema() -> list[dict[str, Any]]:
	return [
		{
			"key": "weaviate_host",
			"label": "Weaviate Host",
			"type": "text",
			"default": "localhost",
			"help_text": "Hostname of the Weaviate server. HTTP and gRPC are assumed to share this host.",
		},
		{
			"key": "weaviate_port",
			"label": "Weaviate HTTP Port",
			"type": "number",
			"default": 8080,
			"min": 1,
			"max": 65535,
			"help_text": "HTTP/REST port of the Weaviate server.",
		},
		{
			"key": "weaviate_grpc_port",
			"label": "Weaviate gRPC Port",
			"type": "number",
			"default": 50051,
			"min": 1,
			"max": 65535,
			"help_text": "gRPC port of the Weaviate server, used for batch imports and queries.",
		},
		{
			"key": "weaviate_api_key",
			"label": "Weaviate API Key",
			"type": "text",
			"secret": True,
			"default": "",
			"help_text": (
				"API key for authenticated Weaviate servers. Leave empty for anonymous access. "
				"Warning: stored in plaintext in Advanced Configuration; prefer anonymous access "
				"on private networks."
			),
		},
		{
			"key": "weaviate_index_name",
			"label": "Collection Name Override",
			"type": "text",
			"default": "",
			"help_text": (
				"Optional Weaviate collection (class) name override. Must start with a capital "
				"letter and contain only letters, digits, and underscores. Defaults to "
				"Huf_<knowledge source name>."
			),
		},
		{
			"key": "hybrid_search",
			"label": "Hybrid Search",
			"type": "boolean",
			"default": False,
			"help_text": "Combine vector similarity with BM25 keyword matching (Weaviate hybrid search).",
		},
		{
			"key": "weaviate_hybrid_alpha",
			"label": "Hybrid Alpha",
			"type": "number",
			"default": DEFAULT_HYBRID_ALPHA,
			"min": 0,
			"max": 1,
			"help_text": "1.0 = meaning only; lower values let exact words override meaning. Measured: 0.5 lost half of the everyday-language questions, 0.75 or higher kept them.",
			"visible_when": {"hybrid_search": True},
		},
	]
