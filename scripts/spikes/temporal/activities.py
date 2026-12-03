"""Activities: thin, retryable wrappers over the HUF v1 API. All I/O lives here."""

from temporalio import activity

import huf_client


@activity.defn
def start_run(agent_id: str, input_text: str, workflow_id: str) -> str:
	# Idempotency-Key = workflow id, so an activity retry cannot start a second run.
	res = huf_client.call(
		"POST", "/responses", {"agent_id": agent_id, "input_text": input_text}, idem=f"start-{workflow_id}"
	)
	body = res.get("data", res)
	return body["response_id"]


@activity.defn
def poll_run(run_id: str) -> dict:
	res = huf_client.call("GET", f"/runs/{run_id}")
	body = res.get("data", res)
	return {"status": body.get("status"), "response": body.get("response")}


@activity.defn
def resume_run(run_id: str, decision: str) -> None:
	huf_client.call("POST", f"/runs/{run_id}/resume", {"decision": decision}, idem=f"resume-{run_id}-{decision}")


@activity.defn
def cancel_run(run_id: str) -> None:
	huf_client.call("POST", f"/runs/{run_id}/cancel", {})
