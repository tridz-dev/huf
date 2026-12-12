# Copyright (c) 2025, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Best-effort ``llm_call`` span emission for one provider round (split out of litellm.py)."""

import time


def record_round_span(context, model, started_at, round_usage, round_cost, finish_reason, stream):
	"""Best-effort ``llm_call`` span for one provider round (ids/counts only; never raises)."""
	try:
		from huf.ai.observability.spans import record_llm_round

		record_llm_round(
			context, model=model, started_at=started_at, ended_at=time.time(), usage=round_usage,
			cost=round_cost, finish_reason=finish_reason if isinstance(finish_reason, str) else None,
			stream=stream,
		)
	except Exception:  # noqa: BLE001, S110 - observability must never fail a run
		pass
