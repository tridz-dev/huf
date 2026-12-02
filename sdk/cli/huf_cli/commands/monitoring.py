"""Health and recent failures."""

from __future__ import annotations

import typer

from ..core import handle
from ..output import dump, table

app = typer.Typer(no_args_is_help=True)


@app.command("health", help="Aggregate health over a window.")
@handle
def health(ctx: typer.Context, window_hours: int = typer.Option(None, "--window-hours")):
    st = ctx.obj
    st.out.data(dump(st.client().monitoring.health(window_hours=window_hours)))


@app.command("failures", help="Recent failed runs.")
@handle
def failures(
    ctx: typer.Context,
    window_hours: int = typer.Option(None, "--window-hours"),
    agent: str = typer.Option(None, "--agent"),
    limit: int = typer.Option(None, "--limit"),
    offset: int = typer.Option(None, "--offset"),
):
    st = ctx.obj
    res = dump(
        st.client().monitoring.failed_runs(
            limit=limit, offset=offset, window_hours=window_hours, agent_id=agent
        )
    )
    st.out.data(res, table(res.get("items", []), ["id", "agent_id", "status"]))
