"""Plain sentences for database and object-storage failures. Never returns raw text, hosts or URLs."""

import re

DB_PASSWORD = "The database refused the password."  # noqa: S105 -- a sentence, not a secret
DB_NAME_OR_USER = "The database name or user was not found."
DB_UNREACHABLE = "The database is not reachable."
DB_SECURE = "The database requires a secure connection."
DB_EXTENSION = "The vector extension could not be enabled. Ask your database administrator to run CREATE EXTENSION IF NOT EXISTS vector."
DB_REASONS = frozenset({DB_PASSWORD, DB_NAME_OR_USER, DB_UNREACHABLE, DB_SECURE, DB_EXTENSION})

STORAGE_BUCKET = "The bucket was not found."
STORAGE_KEY = "The access key or secret was rejected."
STORAGE_UNREACHABLE = "The storage server is not reachable."
STORAGE_LOGIN = "The storage server rejected the login."
STORAGE_OTHER = "The storage server could not list the files. Check the settings and try again."

# Checked in order against the lower-cased "ClassName message".
_DB_PATTERNS = [
	(r"password authentication failed|no password supplied|fe_sendauth|authentication failed", DB_PASSWORD),
	(r"database \"?[^\s\"]*\"? does not exist|role \"?[^\s\"]*\"? does not exist", DB_NAME_OR_USER),
	(
		r"server does not support ssl|ssl (is )?required|sslmode|no encryption|requires? (a )?(secure|ssl)|"
		r"ssl.{0,20}required",
		DB_SECURE,
	),
	(
		r"connection refused|could not connect|timeout|timed out|name or service|could not translate|"
		r"unreachable|no route|connection failed|server closed|connection (reset|error)|operationalerror",
		DB_UNREACHABLE,
	),
]
_PG_HINT = re.compile(r"psycopg|postgres|pgvector|sqlstate|sqlalchemy|\bfatal:")
_BUCKET_CODES = {"nosuchbucket"}
_KEY_CODES = {
	"invalidaccesskeyid", "signaturedoesnotmatch", "accessdenied", "invalidtoken", "expiredtoken",
	"invalidsecurity", "tokenrefreshrequired", "unrecognizedclient",
}
_UNREACHABLE_CLASSES = {
	"endpointconnectionerror", "connecttimeouterror", "readtimeouterror", "connectionerror", "timeouterror",
	"nosuchbucketconnection", "novalidconnectionserror", "sslerror", "connectionrefusederror", "gaierror",
	"proxyconnectionerror", "connectionclosederror",
}


def looks_like_postgres(text: str) -> bool:
	return bool(_PG_HINT.search(text.lower()))


def database_reason(exc: BaseException | str) -> str | None:
	"""Plain sentence for a PostgreSQL failure, or None when it is not one we recognise."""
	text = exc if isinstance(exc, str) else f"{type(exc).__name__} {exc}"
	low = text.lower()
	for pattern, reason in _DB_PATTERNS:
		if re.search(pattern, low):
			return reason
	return None


def storage_reason(exc: BaseException) -> str | None:
	"""Plain sentence for an S3 or SFTP failure, or None when it is not one we recognise."""
	names = {c.__name__.lower() for c in type(exc).__mro__}
	response = getattr(exc, "response", None)
	if isinstance(response, dict):
		code = str((response.get("Error") or {}).get("Code") or "").lower()
		if code in _BUCKET_CODES:
			return STORAGE_BUCKET
		if code in _KEY_CODES:
			return STORAGE_KEY
		return STORAGE_OTHER
	if "authenticationexception" in names:
		return STORAGE_LOGIN
	if names & _UNREACHABLE_CLASSES or isinstance(exc, (OSError, TimeoutError)):  # noqa: UP038
		return STORAGE_UNREACHABLE
	return None
