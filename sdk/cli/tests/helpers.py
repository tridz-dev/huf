import json

import httpx


def env(data, **meta):
    return {"data": data, "meta": meta, "request_id": "req-1"}


def ok(data, status=200):
    return httpx.Response(status, json=env(data), headers={"X-Huf-Api-Version": "v1"})


def err(status, code, message="boom", headers=None):
    return httpx.Response(
        status,
        json={"error": {"code": code, "message": message, "request_id": "r9"}},
        headers={"X-Huf-Api-Version": "v1", **(headers or {})},
    )


def sse(*events, status=200):
    body = "".join(f"data: {json.dumps(e)}\n\n" for e in events)
    return httpx.Response(
        status, text=body, headers={"content-type": "text/event-stream", "X-Huf-Api-Version": "v1"}
    )


class Result:
    def __init__(self, res, requests):
        self.exit_code, self.stdout, self.stderr, self.requests = (
            res.exit_code,
            res.stdout,
            res.stderr,
            requests,
        )
        self.exception = res.exception

    def json(self):
        return json.loads(self.stdout)

    def lines(self):
        return [json.loads(ln) for ln in self.stdout.splitlines() if ln.strip()]
