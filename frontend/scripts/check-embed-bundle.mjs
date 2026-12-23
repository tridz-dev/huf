// Fails the build when the files host apps load from /assets/huf/embed/ are missing or empty, so a deploy that
// skipped an embed build is caught here and not as a 404 on the host page (docs/flow/BUILDER_EMBED.md section 7).
import { readFileSync, statSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const embed = resolve(dirname(fileURLToPath(import.meta.url)), '../../huf/public/embed');
const required = ['huf-flow-builder.js', 'manifest.json', 'deskai-render.js'];
const problems = [];

for (const file of required) {
  try {
    if (statSync(resolve(embed, file)).size === 0) problems.push(`${file} is empty`);
  } catch {
    problems.push(`${file} is missing`);
  }
}
if (!problems.length) {
  const manifest = JSON.parse(readFileSync(resolve(embed, 'manifest.json'), 'utf8'));
  if (!/^\d+\.\d+$/.test(manifest.contract ?? '')) problems.push('manifest.json has no contract version');
}
if (problems.length) {
  console.error(`Huf embed bundle check failed in ${embed}:\n  ${problems.join('\n  ')}`);
  process.exit(1);
}
console.log(`Huf embed bundle ok: ${required.join(', ')}`);
