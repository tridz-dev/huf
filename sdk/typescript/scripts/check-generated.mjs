// Fails if src/generated/schema.d.ts is stale relative to the OpenAPI snapshot.
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
const out = "src/generated/schema.d.ts";
const before = readFileSync(out, "utf8");
execFileSync("npx", ["openapi-typescript", "../../huf/api/v1/tests/openapi_snapshot.json", "-o", out], { stdio: "ignore" });
if (readFileSync(out, "utf8") !== before) {
  console.error("schema.d.ts is stale; run `npm run generate` and commit.");
  process.exit(1);
}
