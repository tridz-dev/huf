"""run / resume / cancel and the event-stream renderer."""

from __future__ import annotations

import sys
import time
from collections.abc import Iterable

import typer
from huf_sdk import StreamEvent

from ..core import handle
from ..output import AWAITING_APPROVAL, RUN_FAILED, TIMEOUT, USAGE, CliExit, dump

POLL_INTERVAL = 1.0
FAILED_STATES = {"failed", "cancelled"}
DONE_STATES = {"completed", *FAILED_STATES}
APPROVAL_EVENTS = {"approval.required"}


def _pretty_run(r: dict) -> str:
    return f"{r.get('id')}  {r.get('status')}" + (f"\n{r['output']}" if r.get("output") else "")


def _finish(st, run: dict) -> None:
    """Map a run's status onto the exit code table after printing it."""
    status = run.get("status")
    st.out.data(run, _pretty_run(run))
    if status in FAILED_STATES:
        raise typer.Exit(RUN_FAILED)
    if status == "requires_action":
        raise typer.Exit(AWAITING_APPROVAL)


def wait_for_run(st, client, run_id: str, timeout: float) -> dict:
    deadline = time.monotonic() + timeout
    while True:
        run = dump(client.runs.get(run_id))
        if run.get("status") in DONE_STATES or run.get("status") == "requires_action":
            return run
        if time.monotonic() >= deadline:
            raise CliExit(
                TIMEOUT,
                f"Timed out after {timeout:g}s waiting for run {run_id} (status {run.get('status')}).",
                "timeout",
            )
        time.sleep(POLL_INTERVAL)


def stream_events(st, events: Iterable[StreamEvent], run_id: str | None = None) -> None:
    """Emit events as NDJSON (--json) or readable text; exit 9 / 10 on failure / approval."""
    awaiting = failed = False
    for ev in events:
        awaiting = awaiting or ev.type in APPROVAL_EVENTS
        failed = failed or ev.type in ("run.failed", "response.failed")
        if st.json_mode:
            st.out.event({"type": ev.type, "id": ev.id, **{k: v for k, v in ev.data.items() if k != "type"}})
        else:
            delta = ev.get("delta") or ev.get("text")
            if ev.type == "message.delta" and delta:
                sys.stdout.write(str(delta))
                sys.stdout.flush()
            elif ev.type == "tool.call":
                print(f"\n[tool] {ev.get('name') or ev.get('tool')}", file=sys.stderr)
            elif ev.type in APPROVAL_EVENTS:
                print(f"\n[approval required] run {ev.get('run_id') or run_id}", file=sys.stderr)
            elif ev.type in ("run.failed", "response.failed"):
                print(f"\n[failed] {ev.get('error') or ev.get('message') or ''}", file=sys.stderr)
    if not st.json_mode:
        print()
    if failed:
        raise typer.Exit(RUN_FAILED)
    if awaiting:
        raise typer.Exit(AWAITING_APPROVAL)


def _read_input(value: str | None) -> str:
    if value == "-" or (value is None and not sys.stdin.isatty()):
        text = sys.stdin.read()
    else:
        text = value or ""
    if not text.strip():
        raise CliExit(USAGE, "Input is required: pass -i TEXT, or pipe text on stdin (-i -).", "usage")
    return text


def register(app: typer.Typer) -> None:
    @app.command("run", help="Run an agent. Use --stream for live events, --wait to block until done.")
    @handle
    def run(
        ctx: typer.Context,
        agent: str = typer.Argument(..., help="Agent id or name."),
        input_: str = typer.Option(None, "--input", "-i", help="Prompt text; '-' reads stdin."),
        conversation: str = typer.Option(None, "--conversation", "-c", help="Continue this conversation."),
        stream: bool = typer.Option(False, "--stream", help="Stream events (NDJSON with --json)."),
        wait: bool = typer.Option(False, "--wait", help="Poll until the run finishes."),
    ):
        st = ctx.obj
        text = _read_input(input_)
        c = st.client()
        if stream:
            stream_events(st, c.responses.stream(agent, text, conversation))
            return
        r = dump(c.responses.create(agent, text, conversation))
        if wait and r.get("status") in ("queued", "running") and r.get("id"):
            r = wait_for_run(st, c, r["id"], st.timeout)
        _finish(st, r)

    @app.command("resume", help="Resume a run that is awaiting approval or input.")
    @handle
    def resume(
        ctx: typer.Context,
        run_id: str,
        decision: str = typer.Option(None, "--decision", help="approve or deny."),
        approval: str = typer.Option(None, "--approval-id"),
        input_: str = typer.Option(None, "--input", "-i"),
        wait: bool = typer.Option(False, "--wait"),
    ):
        st = ctx.obj
        if decision is not None and decision not in ("approve", "deny"):
            raise CliExit(USAGE, "--decision must be 'approve' or 'deny'.", "usage")
        if decision is None and input_ is None:
            raise CliExit(USAGE, "Provide --decision and/or --input.", "usage")
        c = st.client()
        r = dump(c.runs.resume(run_id, decision=decision, approval_id=approval, input=input_))
        if wait and r.get("status") in ("queued", "running"):
            r = wait_for_run(st, c, run_id, st.timeout)
        _finish(st, r)

    @app.command("cancel", help="Cancel a running run.")
    @handle
    def cancel(ctx: typer.Context, run_id: str):
        st = ctx.obj
        c = st.client()
        st.confirm(f"Cancel run {run_id}?")
        st.out.data(dump(c.runs.cancel(run_id)), f"Cancelled {run_id}")
