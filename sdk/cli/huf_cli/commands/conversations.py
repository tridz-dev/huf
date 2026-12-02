from __future__ import annotations

import typer

from ..core import handle
from ..output import dump, table

app = typer.Typer(no_args_is_help=True)


@app.command("list")
@handle
def list_(ctx: typer.Context, agent: str = typer.Option(None, "--agent")):
    st = ctx.obj
    res = dump(st.client().conversations.list(agent))
    st.out.data(res, table(res.get("items", []), ["id", "agent_id", "title"]))


@app.command("get")
@handle
def get(ctx: typer.Context, conversation_id: str):
    st = ctx.obj
    st.out.data(dump(st.client().conversations.get(conversation_id)))


@app.command("messages")
@handle
def messages(ctx: typer.Context, conversation_id: str):
    st = ctx.obj
    res = dump(st.client().conversations.messages(conversation_id))
    pretty = "\n".join(f"[{m.get('role')}] {m.get('content')}" for m in res.get("items", [])) or "(none)"
    st.out.data(res, pretty)


@app.command("create")
@handle
def create(ctx: typer.Context, agent_id: str, title: str = typer.Option(None, "--title")):
    st = ctx.obj
    st.out.data(dump(st.client().conversations.create(agent_id, title)))
