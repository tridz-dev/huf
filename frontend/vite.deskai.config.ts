import path from 'path';
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

/**
 * DeskAI message renderer: huf/public/embed/deskai-render.js (+ lazy chunks: mermaid, shiki langs).
 * emptyOutDir is off so it can sit next to the flow-builder embed; it only clears its own chunks.
 */
export default defineConfig({
  plugins: [
    react(),
    {
      // KaTeX's stylesheet inlines ~1.4 MB of base64 fonts in lib mode. Math renders as native MathML
      // here (deskai-render.css hides the duplicate HTML layer), so drop the stylesheet from this bundle.
      name: 'deskai-skip-katex-css',
      enforce: 'pre',
      resolveId: (id) => (id.endsWith('katex.min.css') ? '\0katex-empty.css' : null),
      load: (id) => (id === '\0katex-empty.css' ? '' : null),
    },
  ],
  publicDir: false,
  resolve: { alias: { '@': path.resolve(__dirname, './src') } },
  define: { 'process.env.NODE_ENV': JSON.stringify('production') },
  build: {
    target: 'es2022',
    outDir: '../huf/public/embed',
    emptyOutDir: false,
    cssCodeSplit: false,
    chunkSizeWarningLimit: 1500,
    lib: {
      entry: 'src/embed/deskai/index.ts',
      formats: ['es'],
      fileName: () => 'deskai-render.js',
      cssFileName: 'deskai-render',
    },
    rollupOptions: { output: { chunkFileNames: 'deskai-render-[name]-[hash].js', assetFileNames: (a) => (a.names?.some((n) => n.endsWith('.css')) ? 'deskai-render.css' : 'deskai-render-[name][extname]') } },
  },
});
