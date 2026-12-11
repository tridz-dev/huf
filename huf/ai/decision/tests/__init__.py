"""Decision Runtime tests."""

try:
	from huf.ai.decision.tests.cleanup_leaked_rows import tag_fixture_rows

	tag_fixture_rows()
except Exception:  # Frappe-free collection (pytest shim) has nothing to tag
	pass
