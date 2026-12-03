# huf/ai/orchestration/scheduler.py

import frappe
from frappe.utils import now_datetime, time_diff_in_seconds

from huf.ai.orchestration.orchestrator import execute_next_step
from huf.ai.runtime.queues import enqueue_job

JOB_TIMEOUT_SECONDS = 1500 # 25 minutes (must stay above the RQ timeout=1200 used when enqueuing)


def _orch_enqueue_lock_key(orch_name: str) -> str:
    return f"orch_enqueue_lock:{orch_name}"

def process_orchestrations():
    """
    Called every minute via scheduler to process active orchestrations.
    1. Checks for stuck jobs (timed out).
    2. Enqueues next steps for idle orchestrations.
    """
    if not frappe.db.exists("DocType", "Agent Orchestration"):
        return

    orchestrations = frappe.get_all(
        "Agent Orchestration",
        filters={"status": ["in", ["Planned", "Running"]]},
        fields=["name"]
    )

    for o in orchestrations:
        try:
            orch = frappe.get_doc("Agent Orchestration", o.name)
            
            is_running = False
            timed_out = False
            for step in orch.agent_orchestration_plan:
                if step.status == "in_progress":
                    last_update = step.modified
                    if not last_update:
                        last_update = orch.modified

                    if time_diff_in_seconds(now_datetime(), last_update) > JOB_TIMEOUT_SECONDS:
                        frappe.log_error(
                            title="Orchestration Scheduler",
                            message=f"Orchestration {o.name} Step {step.step_index} timed out. Marking failed.",
                        )
                        step.status = "failed"
                        orch.error_log = (orch.error_log or "") + f"\nStep {step.step_index} timed out (stuck for > 15m)."
                        orch.status = "Failed"
                        orch.save()
                        frappe.db.commit()
                        timed_out = True
                    else:
                        is_running = True

                    break

            # Orchestration is either still running or was just marked Failed
            # above — either way it must not be enqueued for another step.
            if is_running or timed_out:
                continue

            # Claim this orchestration for this tick so a slow queue backlog
            # (previous tick's job not yet picked up / not yet flipped to
            # in_progress) does not cause a second, fully concurrent
            # execute_next_step job to be enqueued for the same orchestration.
            if not frappe.cache().set(_orch_enqueue_lock_key(o.name), 1, ex=90, nx=True):
                continue

            enqueue_job(
                "flow_step",
                "huf.ai.orchestration.orchestrator.execute_next_step",
                timeout=1200,
                orch_name=orch.name
            )

        except Exception as e:
            frappe.log_error(
                f"Error processing orchestration {o.name}: {str(e)}\n{frappe.get_traceback()}",
                "Orchestration Scheduler Error"
            )
