import path from 'path';
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vitest/config';

export default defineConfig({
	plugins: [react()],
	test: {
		// Default environment stays 'node' for the existing *.test.ts suite (pure
		// logic/mapper tests with no DOM needs). Component tests (*.test.tsx) opt
		// into jsdom per-file via a `// @vitest-environment jsdom` docblock at the
		// top of the file, so the two suites can coexist without a global flip.
		environment: 'node',
		include: ['src/**/*.test.ts', 'src/**/*.test.tsx'],
		testTimeout: 30000,
		hookTimeout: 30000,
		setupFiles: ['./src/setupTests.ts'],
	},
	// The Desk launcher script lives outside frontend/; a test reads it as text.
	server: { fs: { allow: ['..'] } },
	resolve: {
		alias: {
			'@': path.resolve(__dirname, './src'),
		},
	},
});
