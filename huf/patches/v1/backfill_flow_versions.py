def execute():
	"""T05-PR8: a v1 Flow Version for every Active flow without history (idempotent)."""
	from huf.ai.flow.versions.service import backfill_active_flows

	backfill_active_flows()
