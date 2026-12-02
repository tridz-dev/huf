import type { components } from "./generated/schema.js";
import { HufApiError } from "./errors.js";
import { parseSse } from "./sse.js";

export type Agent = components["schemas"]["Agent"];
export type Run = components["schemas"]["Run"];
export type Conversation = components["schemas"]["Conversation"];
export type Message = components["schemas"]["Message"];
export type Principal = components["schemas"]["Principal"];
export type CreateResponseRequest = components["schemas"]["CreateResponseRequest"];

/** Public SSE event emitted by POST /responses with stream=true. */
export interface StreamEvent {
  type: "response.output_text.delta" | "response.completed" | "response.failed" | string;
  [key: string]: unknown;
}

export interface HufClientOptions {
  /** Site origin, e.g. https://huf.example.com */
  baseUrl: string;
  /** Huf API key, sent as X-Huf-Api-Key. */
  apiKey?: string;
  fetch?: typeof fetch;
}

interface Envelope<T> {
  data: T;
  meta?: Record<string, unknown>;
  request_id?: string;
}

const PREFIX = "/huf/api/v1";

export class HufClient {
  private readonly base: string;
  private readonly apiKey?: string;
  private readonly fetchImpl: typeof fetch;

  constructor(opts: HufClientOptions) {
    if (!opts.baseUrl) throw new Error("baseUrl is required");
    this.base = opts.baseUrl.replace(/\/+$/, "");
    this.apiKey = opts.apiKey;
    this.fetchImpl = opts.fetch ?? ((...a) => globalThis.fetch(...a));
  }

  private headers(json = false): Record<string, string> {
    const h: Record<string, string> = { Accept: "application/json" };
    if (this.apiKey) h["X-Huf-Api-Key"] = this.apiKey;
    if (json) h["Content-Type"] = "application/json";
    return h;
  }

  private url(path: string, query?: Record<string, string | undefined>): string {
    const qs = new URLSearchParams();
    for (const [k, v] of Object.entries(query ?? {})) if (v !== undefined) qs.set(k, v);
    const s = qs.toString();
    return `${this.base}${PREFIX}${path}${s ? `?${s}` : ""}`;
  }

  private async fail(res: Response): Promise<never> {
    let code = "http_error";
    let message = res.statusText || `HTTP ${res.status}`;
    let requestId: string | null = null;
    try {
      const body = await res.json();
      if (body?.error) {
        code = body.error.code ?? code;
        message = body.error.message ?? message;
        requestId = body.error.request_id ?? null;
      }
    } catch {
      /* non-JSON error body */
    }
    const ra = res.headers.get("Retry-After");
    const retryAfter = ra && !Number.isNaN(Number(ra)) ? Number(ra) : null;
    throw new HufApiError(res.status, code, message, requestId, retryAfter);
  }

  private async request<T>(method: string, path: string, opts: { query?: Record<string, string | undefined>; body?: unknown } = {}): Promise<T> {
    const res = await this.fetchImpl(this.url(path, opts.query), {
      method,
      headers: this.headers(opts.body !== undefined),
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
    });
    if (!res.ok) return this.fail(res);
    const env = (await res.json()) as Envelope<T>;
    return env.data;
  }

  ping() {
    return this.request<components["schemas"]["Ping"]>("GET", "/ping");
  }
  me() {
    return this.request<Principal>("GET", "/me");
  }
  listAgents() {
    return this.request<components["schemas"]["AgentList"]>("GET", "/agents");
  }
  getAgent(agentId: string) {
    return this.request<Agent>("GET", `/agents/${encodeURIComponent(agentId)}`);
  }
  listConversations(agentId?: string) {
    return this.request<components["schemas"]["ConversationList"]>("GET", "/conversations", { query: { agent_id: agentId } });
  }
  createConversation(agentId: string, title?: string) {
    return this.request<Conversation>("POST", "/conversations", { body: { agent_id: agentId, title } });
  }
  getConversation(id: string) {
    return this.request<Conversation>("GET", `/conversations/${encodeURIComponent(id)}`);
  }
  listMessages(conversationId: string) {
    return this.request<components["schemas"]["MessageList"]>("GET", `/conversations/${encodeURIComponent(conversationId)}/messages`);
  }
  getRun(runId: string) {
    return this.request<Run>("GET", `/runs/${encodeURIComponent(runId)}`);
  }
  /** Run an agent turn (queue-first, JSON). */
  createResponse(req: { agent_id: string; input: string; conversation_id?: string }) {
    return this.request<Run>("POST", "/responses", { body: { ...req, stream: false } });
  }

  /** Run an agent turn as SSE; yields public stream events. */
  async *streamResponse(req: { agent_id: string; input: string; conversation_id?: string }, signal?: AbortSignal): AsyncGenerator<StreamEvent> {
    const res = await this.fetchImpl(this.url("/responses"), {
      method: "POST",
      headers: { ...this.headers(true), Accept: "text/event-stream" },
      body: JSON.stringify({ ...req, stream: true }),
      signal,
    });
    if (!res.ok) return this.fail(res);
    if (!res.body) throw new HufApiError(res.status, "no_body", "Streaming response had no body");
    for await (const ev of parseSse(res.body)) yield ev as StreamEvent;
  }
}
