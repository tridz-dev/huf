import { describe, expect, it } from "vitest";
import { HufClient, HufApiError } from "../src";

type Call = { url: string; init: RequestInit };
function mock(resp: (c: Call) => Response) {
  const calls: Call[] = [];
  const f = (async (url: string, init: RequestInit) => {
    const c = { url, init };
    calls.push(c);
    return resp(c);
  }) as unknown as typeof fetch;
  return { calls, client: new HufClient({ baseUrl: "https://h.test/", apiKey: "k1", fetch: f }) };
}
const json = (d: unknown, status = 200, h: Record<string, string> = {}) =>
  new Response(JSON.stringify(d), { status, headers: { "Content-Type": "application/json", ...h } });
const sse = (chunks: string[]) =>
  new Response(new ReadableStream({ start(c) { chunks.forEach((x) => c.enqueue(new TextEncoder().encode(x))); c.close(); } }), {
    headers: { "Content-Type": "text/event-stream" },
  });

describe("HufClient", () => {
  it("sends api key header, unwraps envelope, builds url", async () => {
    const { calls, client } = mock(() => json({ data: { items: [] }, request_id: "r" }));
    const out = await client.listConversations("a b");
    expect(out.items).toEqual([]);
    expect(calls[0].url).toBe("https://h.test/huf/api/v1/conversations?agent_id=a+b");
    expect((calls[0].init.headers as Record<string, string>)["X-Huf-Api-Key"]).toBe("k1");
  });

  it("encodes path params", async () => {
    const { calls, client } = mock(() => json({ data: {} }));
    await client.getAgent("x/y");
    expect(calls[0].url).toContain("/agents/x%2Fy");
  });

  it("posts createResponse with stream=false", async () => {
    const { calls, client } = mock(() => json({ data: { id: "run1" } }));
    const run = await client.createResponse({ agent_id: "a", input: "hi" });
    expect(run.id).toBe("run1");
    expect(JSON.parse(calls[0].init.body as string)).toEqual({ agent_id: "a", input: "hi", stream: false });
  });

  it("maps error envelope and Retry-After (403/429)", async () => {
    const { client } = mock(() => json({ error: { code: "rate_limited", message: "slow", request_id: "rq" } }, 429, { "Retry-After": "7" }));
    const err = await client.me().catch((e) => e);
    expect(err).toBeInstanceOf(HufApiError);
    expect(err).toMatchObject({ status: 429, code: "rate_limited", requestId: "rq", retryAfter: 7 });
    const m2 = mock(() => json({ error: { code: "forbidden", message: "no scope" } }, 403));
    await expect(m2.client.listAgents()).rejects.toMatchObject({ status: 403, code: "forbidden" });
  });

  it("handles non-JSON error bodies", async () => {
    const { client } = mock(() => new Response("boom", { status: 502 }));
    await expect(client.ping()).rejects.toMatchObject({ status: 502, code: "http_error" });
  });

  it("streams SSE events across chunk boundaries", async () => {
    const { calls, client } = mock(() =>
      sse(['data: {"type":"response.output_text.delta","delta":"He"}\n', '\ndata: {"type":"response.output_te', 'xt.delta","delta":"llo"}\r\n\r\n', 'data: {"type":"response.completed","output":"Hello"}\n\n'])
    );
    const evs = [];
    for await (const e of client.streamResponse({ agent_id: "a", input: "hi" })) evs.push(e);
    expect(evs.map((e) => e.type)).toEqual(["response.output_text.delta", "response.output_text.delta", "response.completed"]);
    expect(JSON.parse(calls[0].init.body as string).stream).toBe(true);
  });

  it("stream: pre-flight validation error raises HufApiError", async () => {
    const { client } = mock(() => json({ error: { code: "validation_error", message: "Run Immediately" } }, 400));
    const it = client.streamResponse({ agent_id: "a", input: "x" });
    await expect(it.next()).rejects.toMatchObject({ status: 400 });
  });

  it("stream: ignores malformed and [DONE] frames", async () => {
    const { client } = mock(() => sse(["data: not-json\n\n", "data: [DONE]\n\n", 'data: {"type":"response.failed","error":"x"}'])); // unterminated final frame
    const evs = [];
    for await (const e of client.streamResponse({ agent_id: "a", input: "x" })) evs.push(e);
    expect(evs).toEqual([{ type: "response.failed", error: "x" }]);
  });

  it("requires baseUrl", () => {
    expect(() => new HufClient({ baseUrl: "" })).toThrow();
  });
});
