from __future__ import annotations

import typer

from ..core import handle
from ..output import dump, table
from .run import stream_events

app = typer.Typer(no_args_is_help=True)


@app.command("list")
@handle
def list_(
    ctx: typer.Context,
    agent: str = typer.Option(None, "--agent"),
    status: str = typer.Option(None, "--status"),
    since: str = typer.Option(None, "--since"),
    limit: int = typer.Option(None, "--limit"),
    cursor: str = typer.Option(None, "--cursor"),
    all_: bool = typer.Option(False, "--all", help="Follow cursors and return every run."),
):
    st = ctx.obj
    c = st.client()
    if all_:
        items = [
            dump(r)
            for r in c.runs.list(agent_id=agent, status=status, since=since, limit=limit, cursor=cursor)
        ]
        res = {"items": items}
    else:
        res = dump(c.runs.list_page(agent_id=agent, status=status, since=since, limit=limit, cursor=cursor))
    st.out.data(res, table(res.get("items", []), ["id", "agent_id", "status"]))


@app.command("get")
@handle
def get(ctx: typer.Context, run_id: str):
    st = ctx.obj
    st.out.data(dump(st.client().runs.get(run_id)))


@app.command("events")
@handle
def events(
    ctx: typer.Context,
    run_id: str,
    after: str = typer.Option(None, "--after", help="Only events after this event id."),
    follow: bool = typer.Option(False, "--follow", "-f", help="Stream events until the run ends."),
):
    st = ctx.obj
    c = st.client()
    if follow:
        stream_events(st, c.runs.stream_events(run_id, after), run_id)
        return
    res = dump(c.runs.events(run_id, after))
    pretty = "\n".join(f"{e.get('id')}  {e.get('type')}" for e in res.get("items", [])) or "(none)"
    st.out.data(res, pretty)
