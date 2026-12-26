# External providers

> **Readiness self-assessment, not a certification or audit report. Dated 2026-12-26.**

Huf sends data to third parties only when the operator configures them. Provider code is under `huf/ai/providers/` (openai.py, anthropic.py, google.py, openrouter.py, litellm.py), channel adapters under `huf/ai/gateway_adapters/`, and brand metadata in `huf/ai/provider_brands.json`.

| Provider type | Examples (configured per site) | Data sent | Configured in | Operator checks |
|---|---|---|---|---|
| LLM inference | OpenAI, Anthropic, Google Gemini, OpenRouter, Groq, any LiteLLM-supported provider | Prompts, history, retrieved knowledge, tool results, attachments | AI Provider, AI Model, OpenAI/Groq Settings | DPA, data-retention and training opt-out, region |
| Local models | Ollama, LM Studio | Same, stays on operator hardware | AI Provider | Host security |
| Voice and speech | ElevenLabs; provider speech-to-text and text-to-speech | Audio, transcripts | ElevenLabs Settings, Voice Engine | DPA, voice consent |
| Messaging channels | WhatsApp Cloud API (Meta), Telegram, Slack, Microsoft Teams, Discord, Instagram, Messenger, Google Chat, email, SMS, VK, WeCom | Outbound replies, media; inbound messages arrive from them | Gateway, Teams Gateway Settings, Channel Embedded Signup Settings | Platform terms, business verification, consent for marketing |
| Tools and MCP | Operator-added MCP servers, HTTP APIs, remote Frappe sites, SSH hosts | Tool arguments | MCP Server, Agent Tool, Remote Site, SSH Connection | Each is a separate processor/recipient |
| Observability | OTLP collector, Langfuse (docs/langfuse-otlp/) | Span metadata; content only if capture enabled | Agent Settings | Hosting location |
| Pricing data | Model price sync (huf/ai/price_sync/) | No personal data | Agent Settings | — |
| Frappe Cloud API | Bench/site cache (frappe_cloud_cached_*) | Account metadata | Integration settings | — |

Credentials for all of these are stored in encrypted Password fields (see docs/architecture/security.md). Keep a list of the providers actually enabled on your site, with contract and DPA status, and review it yearly.
