import path from 'path';
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

/** Evidence harness: draws the real canvas components with a stubbed artifact API. Not shipped. */
export default defineConfig({
  root: 'harness',
  base: './',
  plugins: [react()],
  resolve: {
    alias: [
      { find: '@/services/artifactApi', replacement: path.resolve(__dirname, 'harness/artifactApiStub.ts') },
      { find: '@', replacement: path.resolve(__dirname, 'src') },
    ],
  },
  build: { outDir: path.resolve(__dirname, 'harness-dist'), emptyOutDir: true, rollupOptions: { input: path.resolve(__dirname, 'harness/deskai-canvas.html') } },
});
