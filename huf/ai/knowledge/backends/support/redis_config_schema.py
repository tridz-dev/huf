"""Advanced-configuration field schema for the Redis backend."""

from typing import Any


def advanced_config_schema() -> list[dict[str, Any]]:
	return [
		{
			"key": "redis_host",
			"label": "Redis Host",
			"type": "text",
			"default": "localhost",
			"help_text": "Hostname or IP of the Redis server.",
		},
		{
			"key": "redis_port",
			"label": "Redis Port",
			"type": "number",
			"default": 6379,
			"min": 1,
			"max": 65535,
			"help_text": "Port of the Redis server.",
		},
		{
			"key": "redis_username",
			"label": "Redis Username",
			"type": "text",
			"default": "",
			"help_text": "Optional Redis ACL username.",
		},
		{
			"key": "redis_password",
			"label": "Redis Password",
			"type": "text",
			"secret": True,
			"default": "",
			"help_text": (
				"Optional Redis password. Warning: stored in plain text inside "
				"Advanced Configuration JSON — prefer an unauthenticated local "
				"Redis or network-level access control."
			),
		},
		{
			"key": "redis_index_prefix",
			"label": "Redis Index Prefix",
			"type": "text",
			"default": "huf",
			"help_text": "Prefix used to build the RediSearch index name and keys.",
		},
	]
