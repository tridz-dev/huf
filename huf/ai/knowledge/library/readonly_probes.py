"""Test-connection probes for Redis and PostgreSQL. They only read: nothing is ever created on the server."""

from huf.ai.knowledge.library.external_errors import DB_EXTENSION

PROBE_TIMEOUT_S = 8


def probe_redis(config: dict) -> tuple[bool, str]:
	"""PING and FT._LIST (needs the search module). Does not build the index."""
	import redis

	kwargs = {
		"host": config.get("redis_host") or "localhost",
		"port": int(config.get("redis_port") or 6379),
		"socket_connect_timeout": PROBE_TIMEOUT_S,
		"socket_timeout": PROBE_TIMEOUT_S,
	}
	for key, arg in (("redis_username", "username"), ("redis_password", "password")):
		if config.get(key):
			kwargs[arg] = config[key]
	client = redis.Redis(**kwargs)
	try:
		client.ping()
		client.execute_command("FT._LIST")
		return True, "Healthy"
	finally:
		client.close()


def probe_pgvector(config: dict) -> tuple[bool, str]:
	"""SELECT 1, then check the vector extension is available. No CREATE of any kind."""
	from sqlalchemy import create_engine, text

	from huf.ai.knowledge.backends.pgvector_backend import PGVectorBackend

	backend = PGVectorBackend()
	backend.config = config
	backend._validate_config()
	engine = create_engine(backend._get_sqlalchemy_url(), connect_args={"connect_timeout": PROBE_TIMEOUT_S})
	try:
		with engine.connect() as conn:
			conn.execute(text("SELECT 1"))
			found = conn.execute(text("SELECT 1 FROM pg_available_extensions WHERE name = 'vector'")).fetchone()
	finally:
		engine.dispose()
	return (True, "Healthy") if found else (False, DB_EXTENSION)


def probe_couchbase(config: dict) -> tuple[bool, str]:
	"""Connect and ping the bucket. No collection or index is created."""
	from huf.ai.knowledge.backends.couchbase_backend import CouchbaseBackend
	from huf.ai.knowledge.backends.couchbase_backend.client import require_dependencies

	require_dependencies()
	backend = CouchbaseBackend()
	backend.config = config
	backend.knowledge_source = "connectiontest"
	return backend.test_connection()


PROBES = {"redis": probe_redis, "pgvector": probe_pgvector, "couchbase": probe_couchbase}
