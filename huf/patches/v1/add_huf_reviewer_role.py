def execute():
	"""T04-PR10: create the Huf Reviewer role on existing sites (idempotent)."""
	from huf.install import ensure_reviewer_role

	ensure_reviewer_role()
