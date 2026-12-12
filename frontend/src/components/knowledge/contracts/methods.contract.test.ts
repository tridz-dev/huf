import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative, resolve } from 'node:path';
import { describe, expect, it } from 'vitest';

const root = resolve(__dirname, '../../../../..');
const walk = (dir: string, ok: (p: string) => boolean): string[] =>
  readdirSync(dir).flatMap((n) => {
    const p = join(dir, n);
    if (n === 'node_modules' || n === '__pycache__') return [];
    return statSync(p).isDirectory() ? walk(p, ok) : ok(p) ? [p] : [];
  });

interface Call { file: string; method: string; verb: 'GET' | 'POST' | 'ANY' }
interface Endpoint { methods: string[] | null }

/** Text of the call whose "(" is at `open`, by paren balance. */
function callText(src: string, open: number): string {
  let depth = 0;
  for (let i = open; i < src.length; i++) {
    if (src[i] === '(') depth++;
    else if (src[i] === ')' && --depth === 0) return src.slice(open, i + 1);
  }
  return src.slice(open);
}

export function frontendCalls(): { calls: Call[]; unresolved: string[] } {
  const services = join(root, 'frontend/src/services');
  const files = [
    ...walk(services, (p) => /Api\.ts$/.test(p) && /knowledge/i.test(relative(services, p))),
    ...walk(join(root, 'frontend/src/components/knowledge'), (p) => /Api\.ts$/.test(p)),
  ];
  const calls: Call[] = [];
  const unresolved: string[] = [];
  for (const file of files) {
    const src = readFileSync(file, 'utf8');
    const consts = Object.fromEntries([...src.matchAll(/const (\w+)\s*=\s*'([^']+)'/g)].map((m) => [m[1], m[2]]));
    for (const m of src.matchAll(/\b(call\.get|call\.post|apiCall)(?:<[^(]*?>)?\(/g)) {
      const text = callText(src, m.index! + m[0].length - 1);
      const first = /^\(\s*(?:'([^']+)'|`([^`]+)`)/.exec(text);
      const rel = relative(root, file);
      if (!first) { unresolved.push(`${rel}: ${text.slice(0, 50)}`); continue; }
      const raw = first[1] ?? first[2].replace(/\$\{(\w+)\}/g, (_, k) => consts[k] ?? `\${${k}}`);
      if (raw.includes('${')) { unresolved.push(`${rel}: ${raw}`); continue; }
      const verb = m[1] === 'call.get' ? 'GET' : m[1] === 'call.post' ? 'POST' : (/verb:\s*'(GET|POST)'/.exec(text)?.[1] as 'GET' | 'POST') ?? 'POST';
      calls.push({ file: rel, method: raw, verb });
    }
  }
  return { calls, unresolved };
}

export function pythonEndpoints(): Map<string, Endpoint> {
  const out = new Map<string, Endpoint>();
  for (const file of walk(join(root, 'huf'), (p) => p.endsWith('.py') && !p.includes('/tests/'))) {
    const src = readFileSync(file, 'utf8');
    const mod = relative(root, file).replace(/\.py$/, '').replace(/\/__init__$/, '').split('/').join('.');
    for (const m of src.matchAll(/@frappe\.whitelist\(([^)]*)\)\s*\n(?:@[^\n]+\n)*(?:async )?def (\w+)/g)) {
      const verbs = /methods\s*=\s*\[([^\]]*)\]/.exec(m[1]);
      out.set(`${mod}.${m[2]}`, { methods: verbs ? [...verbs[1].matchAll(/"(\w+)"|'(\w+)'/g)].map((x) => (x[1] ?? x[2]).toUpperCase()) : null });
    }
  }
  return out;
}

describe('frontend knowledge calls <-> @frappe.whitelist declarations', () => {
  const { calls, unresolved } = frontendCalls();
  const endpoints = pythonEndpoints();
  const ours = calls.filter((c) => c.method.startsWith('huf.'));

  it('finds the calls (guards against the scanner going blind)', () => {
    expect(ours.length).toBeGreaterThan(20);
    expect(endpoints.size).toBeGreaterThan(50);
    expect(unresolved).toEqual([]);
  });

  it('every called huf method is whitelisted', () => {
    expect(ours.filter((c) => !endpoints.has(c.method)).map((c) => `${c.file}: ${c.method}`)).toEqual([]);
  });

  it('every HTTP verb the frontend uses is allowed by the endpoint (GET to a POST-only method is a 405)', () => {
    const bad = ours.filter((c) => {
      const e = endpoints.get(c.method);
      return e?.methods && !e.methods.includes(c.verb);
    });
    expect(bad.map((c) => `${c.file}: ${c.verb} ${c.method} (allowed ${endpoints.get(c.method)!.methods})`)).toEqual([]);
  });
});
