from __future__ import annotations

import typer

from ..core import handle
from ..output import dump, table

app = typer.Typer(no_args_is_help=True)


@app.command("list")
@handle
def list_(ctx: typer.Context):
    st = ctx.obj
    res = dump(st.client().agents.list())
    st.out.data(res, table(res.get("items", []), ["id", "name"]))


@app.command("get")
@handle
def get(ctx: typer.Context, agent_id: str = typer.Argument(...)):
    st = ctx.obj
    st.out.data(dump(st.client().agents.get(agent_id)))
