# Data flows

> **Readiness self-assessment, not a certification or audit report. Dated 2026-12-26.**

```mermaid
flowchart LR
  U[End user: web chat, Desk, API] --> H[Huf on Frappe site]
  C[Channels: WhatsApp, Telegram, Slack, Teams, email, SMS, Discord, Instagram, Messenger, Google Chat, VK, WeCom] <--> H
  H --> DB[(MariaDB + files)]
  H --> R[(Redis queues/cache)]
  H --> LLM[Model providers: OpenAI, Anthropic, Google, OpenRouter, LiteLLM-routed, Groq, local Ollama/LM Studio]
  H --> V[Voice: ElevenLabs, provider speech APIs]
  H --> T[Tools: HTTP requests, MCP servers, remote sites, SSH, runners]
  H -.optional.-> O[OTLP / Langfuse telemetry]
  DB --> B[(Backups: operator)]
```

| Flow | Data | Transport | Control in repo |
|---|---|---|---|
| User to Huf | Messages, files | HTTPS (operator TLS) | Frappe auth; record access (huf/ai/record_access.py) |
| Channel webhook to Huf | Inbound messages, sender IDs, media | HTTPS webhooks | Gateway routing, access entries and consent (huf/ai/gateway_service.py) |
| Huf to model provider | System prompt, conversation history, retrieved knowledge, tool results, attachments | HTTPS via provider SDK or LiteLLM (huf/ai/providers/) | Key read server-side at call time; per-agent model allow-list |
| Huf to tools | Tool arguments chosen by the model | HTTPS, MCP, SSH | Tool confirmation, execution profiles, SSRF guard (huf/ai/outbound/ssrf.py), network access policies |
| Huf to telemetry (optional) | Span attributes | OTLP | Off unless `otel_enabled`; content hashed unless `otel_capture_content` (huf/ai/observability/redact.py) |
| Huf to backups | Full database and files | Operator-defined | Operator |

Cross-border transfers: any provider outside the operator's jurisdiction means a transfer. The operator chooses providers (including local models to keep data on-premises) and needs transfer mechanisms (for example EU SCCs).
