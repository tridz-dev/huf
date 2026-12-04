"""Activities: thin, retryable wrappers over the HUF v1 API. All I/O lives here."""

from temporalio import activity

import huf_client


@activity.defn
def start_run(agent_id: str, input_text: str, workflow_id: str) -> str:
	# POST /responses does NOT honour Idempotency-Key (only /runs/{id}/resume does), so the header below is
	# informational and a retry of this activity can start a second run. The workflow therefore gives this
	# activity a single attempt.
	res = huf_client.call(
		"POST", "/responses", {"agent_id": agent_id, "input_text": input_text}, idem=f"start-{workflow_id}"
	)
	body = res.get("data", res)
	return body["response_id"]


@activity.defn
def poll_run(run_id: str) -> dict:
	res = huf_client.call("GET", f"/runs/{run_id}")
	body = res.get("data", res)
	# The v1 run shape names the result `output`.
	return {"status": body.get("status"), "output": body.get("output")}


@activity.defn
def pending_approvals(run_id: str) -> list[str]:
	"""Approval ids currently waiting. `approval.required` is listed only while pending, so read the whole log."""
	res = huf_client.call("GET", f"/runs/{run_id}/events")
	body = res.get("data", res)
	return [e["data"]["approval_id"] for e in body.get("items", []) if e.get("type") == "approval.required"]


@activity.defn
def resume_run(run_id: str, decision: str, approval_id: str) -> None:
	huf_client.call(
		"POST",
		f"/runs/{run_id}/resume",
		{"decision": decision, "approval_id": approval_id},
		idem=f"resume-{run_id}-{approval_id}-{decision}",
	)


@activity.defn
def cancel_run(run_id: str) -> None:
	huf_client.call("POST", f"/runs/{run_id}/cancel", {})
