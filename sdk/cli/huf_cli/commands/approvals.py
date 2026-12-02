"""Pending approvals: list / approve / deny."""

from __future__ import annotations

import typer

from ..core import handle
from ..output import dump, table

app = typer.Typer(no_args_is_help=True)


@app.command("list")
@handle
def list_(
    ctx: typer.Context,
    source: str = typer.Option(None, "--source"),
    limit: int = typer.Option(None, "--limit"),
):
    st = ctx.obj
    res = dump(st.client().approvals.list(source=source, limit=limit))
    st.out.data(res, table(res.get("items", []), ["id", "source", "status"]))


def _decide(decision: str):
    @handle
    def cmd(
        ctx: typer.Context,
        approval_id: str,
        comment: str = typer.Option(None, "--comment"),
    ):
        st = ctx.obj
        st.out.data(dump(st.client().approvals.decide(approval_id, decision, comment=comment)))

    return cmd


app.command("approve", help="Approve a pending request.")(_decide("approve"))
app.command("deny", help="Deny a pending request.")(_decide("deny"))
