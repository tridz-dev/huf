# @huf/sdk

Thin TypeScript client for the Huf public developer API (`/huf/api/v1`).
Types are generated from the OpenAPI snapshot (`huf/api/v1/tests/openapi_snapshot.json`).

```ts
import { HufClient } from "@huf/sdk";
const huf = new HufClient({ baseUrl: "https://my.site", apiKey: process.env.HUF_API_KEY });
const run = await huf.createResponse({ agent_id: "my-agent", input: "hello" });
for await (const ev of huf.streamResponse({ agent_id: "my-agent", input: "hi" })) console.log(ev);
```

Streaming requires the agent to have Run Immediately enabled (server policy).

Dev: `npm install`, `npm run generate` (regenerate types), `npm run check:generated`, `npm run typecheck`, `npm test`, `npm run build`.
