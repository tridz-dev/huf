from huf_sdk.streaming import parse_sse


def test_multiline_comments_crlf_done_and_bad_json():
    lines = [": keepalive", "id: 1", "event: run.started", 'data: {"a": 1}', "", "data: not json", "",
             "data: [DONE]", "", 'data: {"type": "x",', 'data: "k": 2}', "", 'data: {"type":"tail"}']
    out = list(parse_sse(ln + "\r\n" for ln in lines))
    assert [(e.type, e.id) for e in out] == [("run.started", "1"), ("x", None), ("tail", None)]
    assert out[1]["k"] == 2


def test_non_object_payload_ignored():
    assert list(parse_sse(["data: [1,2]", ""])) == []
