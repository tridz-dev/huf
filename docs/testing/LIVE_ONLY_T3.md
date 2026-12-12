# Live-only checks (T3)

These checks need a real model, a real third-party service or a real device, so they are not part of the deterministic regression run (`python3 scripts/qa/run_fast.py`, tiers T0 to T2). Each is covered as far as possible by a fake, recorded payload or emulator test; the entry says what stays live and why.

| Area | Stays live | Why | Deterministic cover |
| --- | --- | --- | --- |
| Agent answers (all providers) | A model choosing and using a tool, answer quality, follow-up recall | Model output is not deterministic | Prompt assembly, tool wiring and error mapping tests |
| Knowledge embeddings | Real Gemini or OpenAI embeddings and retrieval quality | Needs provider keys and varies by model version | Backend, dimension and error-mapping tests; emulator tests for pgvector and Qdrant |
| Search and Couchbase backends | Elasticsearch, OpenSearch and Couchbase 7.6/8.0 against a real server | No client or image in the test environments; Couchbase needs several ports | Config, similarity and probe-cleanup matrices |
| Cloud storage | Real AWS S3 and R2 behaviours, SFTP key auth | Account and credentials | Stubbed S3 and in-memory SFTP replays, S3/SFTP emulator tests |
| OCR and vision | Real Gemini, OpenAI, Anthropic and Mistral accuracy; chat attachments | Provider output and keys | Faked OCR endpoint, page and fallback matrices |
| Voice | Real realtime session and audio playback in a browser | Audio devices and provider session | Session, default-model and hook tests with fake WebSocket and audio |
| WhatsApp | Real Meta signature, handset 24h window, Embedded Signup, calls, template approval, whether a reaction opens the window | Needs Meta and a phone | Window boundaries, recorded relay payload replay, parking tests |
| Telegram | Real delivery of the failure notice on the test bot, real provider auth errors | Needs the bot and a provider | Failure-notice path, transport and settings tests |
| MCP | Third-party MCP servers and real OAuth providers | External services | Loopback fake MCP server end to end |
| Procedures and flows | Live runs with real models and tool timing | Model output | Runtime, validator and wall-time tests with fake clocks |
