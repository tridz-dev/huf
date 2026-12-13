
/**
 * Formats an arbitrary tool payload as a single-line, truncated, mono key-summary,
 * e.g. `{ description: "hello" }`. Used as the default (non-code-block) view for
 * tool input/output — payloads are a footnote, not a syntax-highlighted panel.
 */
export function summarizeToolPayload(payload: unknown, maxKeys = 4): string {
  if (payload === null || payload === undefined) return "{}";
  if (typeof payload === "string") {
    return payload.length > 80 ? `${payload.slice(0, 80)}…` : payload;
  }
  if (typeof payload !== "object") return String(payload);
  if (Array.isArray(payload)) {
    return `[${payload.length} item${payload.length === 1 ? "" : "s"}]`;
  }

  const entries = Object.entries(payload as Record<string, unknown>);
  if (entries.length === 0) return "{}";

  const shown = entries.slice(0, maxKeys);
  const parts = shown.map(([key, value]) => `${key}: ${summarizeValue(value)}`);
  const remaining = entries.length - shown.length;
  const rest = remaining > 0 ? `, …+${remaining}` : "";
  return `{ ${parts.join(", ")}${rest} }`;
}

function summarizeValue(value: unknown, maxLen = 40): string {
  if (value === null) return "null";
  if (value === undefined) return "undefined";
  if (typeof value === "string") {
    const truncated = value.length > maxLen ? `${value.slice(0, maxLen)}…` : value;
    return JSON.stringify(truncated);
  }
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  if (Array.isArray(value)) {
    return `[${value.length} item${value.length === 1 ? "" : "s"}]`;
  }
  if (typeof value === "object") {
    const keys = Object.keys(value as Record<string, unknown>);
    return `{${keys.length} field${keys.length === 1 ? "" : "s"}}`;
  }
  return String(value);
}

export function parseJsonPayload(value: unknown): object | null {
  if (value && typeof value === "object") return value as object;
  if (typeof value === "string") {
    const trimmed = value.trim();
    if (trimmed.startsWith("{") || trimmed.startsWith("[")) {
      try {
        const parsed = JSON.parse(trimmed);
        if (parsed && typeof parsed === "object") return parsed;
      } catch {
        return null;
      }
    }
  }
  return null;
}
