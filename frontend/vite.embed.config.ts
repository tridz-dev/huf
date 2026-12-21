import { defineConfig, type Plugin } from 'vite';
import { EMBED_CONTRACT } from './src/embed/contract';

/** `manifest.json` next to the bundle: hosts and deploy checks can read the contract without loading the script. */
function embedManifest(): Plugin {
  return {
    name: 'huf-embed-manifest',
    generateBundle() {
      this.emitFile({
        type: 'asset',
        fileName: 'manifest.json',
        source: `${JSON.stringify({ element: 'huf-flow-builder', file: 'huf-flow-builder.js', contract: EMBED_CONTRACT }, null, 2)}\n`,
      });
    },
  };
}

/**
 * The host-page bundle for `<huf-flow-builder>`: one file with a stable name, at /assets/huf/embed/. Part of
 * `yarn build`, which `bench build` runs for this app; `scripts/check-embed-bundle.mjs` fails the build without it.
 */
export default defineConfig({
  publicDir: false,
  plugins: [embedManifest()],
  build: {
    target: 'es2022',
    outDir: '../huf/public/embed',
    emptyOutDir: true,
    lib: { entry: 'src/embed/huf-flow-builder.ts', formats: ['es'], fileName: () => 'huf-flow-builder.js' },
  },
});
