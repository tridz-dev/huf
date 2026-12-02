"""Contract tests against the committed OpenAPI snapshot."""

import json
import re

import pytest

from huf_sdk import Huf, models

from .conftest import SNAPSHOT, json_resp

SPEC = json.loads(SNAPSHOT.read_text())

# operationId -> callable(client) exercising it
CALLS = {
    "ping": lambda c: c.ping(),
    "me": lambda c: c.me(),
    "listAgents": lambda c: c.agents.list(),
    "getAgent": lambda c: c.agents.get("a"),
    "listConversations": lambda c: c.conversations.list(),
    "createConversation": lambda c: c.conversations.create("a"),
    "getConversation": lambda c: c.conversations.get("c"),
    "listMessages": lambda c: c.conversations.messages("c"),
    "createResponse": lambda c: c.responses.create("a", "hi"),
    "getRun": lambda c: c.runs.get("r"),
    "listRuns": lambda c: list(c.runs.list_page()) and None,
    "listRunEvents": lambda c: c.runs.events("r"),
    "cancelRun": lambda c: c.runs.cancel("r"),
    "resumeRun": lambda c: c.runs.resume("r", decision="deny"),
}
# the OpenAPI document endpoint is deliberately not wrapped (use `httpx` directly)
UNWRAPPED = {"getOpenApi"}


def operations():
    for path, item in SPEC["paths"].items():
        for method, op in item.items():
            yield op["operationId"], method.upper(), path


def test_every_operation_has_an_sdk_call():
    ids = {o for o, _, _ in operations()}
    assert ids - UNWRAPPED <= set(CALLS), ids - UNWRAPPED - set(CALLS)


@pytest.mark.parametrize("op_id,method,path", [o for o in operations() if o[0] in CALLS])
def test_operation_hits_documented_route(op_id, method, path):
    seen = []

    import httpx

    def handler(req):
        seen.append(req)
        return json_resp({"items": [], "id": "x"})
    c = Huf("https://x.test", "K", transport=httpx.MockTransport(handler))
    CALLS[op_id](c)
    pattern = "^" + re.sub(r"\{[^}]+\}", "[^/]+", path) + "$"
    assert seen[0].method == method and re.match(pattern, seen[0].url.path), (seen[0].url.path, path)


def test_models_cover_all_snapshot_schemas():
    for name in SPEC["components"]["schemas"]:
        if name == "ErrorEnvelope":
            assert hasattr(models, name)
        elif name != "Meta":
            assert hasattr(models, name), name


def test_run_event_types_match_spec_enum():
    enum = SPEC["components"]["schemas"]["RunEvent"]["properties"]["type"]["enum"]
    assert models.RunEvent.model_validate({"id": "1", "type": enum[0], "data": {}})
    with pytest.raises(ValueError):
        models.RunEvent.model_validate({"id": "1", "type": "bogus", "data": {}})


def test_error_envelope_model():
    e = models.ErrorEnvelope.model_validate({"error": {"code": "c", "message": "m"}})
    assert e.error.code == "c"
