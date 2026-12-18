// Removes the previous DeskAI renderer build (hashed chunks) without touching other embeds.
import { readdirSync, rmSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const dir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../huf/public/embed');
try {
  for (const f of readdirSync(dir)) if (f.startsWith('deskai-render')) rmSync(path.join(dir, f), { force: true });
} catch (e) {
  if (e.code !== 'ENOENT') throw e;
}
