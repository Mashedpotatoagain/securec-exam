import tailwindcss from '@tailwindcss/vite';
import react from '@vitejs/plugin-react';
import { loadEnv, type Plugin } from 'vite';
import { defineConfig } from 'vitest/config';
// The file extension is required by Vite's native config loader.
import { applyContentSecurityPolicy } from './src/lib/csp.ts';

/** Development default. A production build talks to its own origin unless told otherwise. */
const DEV_API_BASE_URL = 'http://127.0.0.1:8000';
const DEV_PORT = 5173;

/**
 * Completes the Content-Security-Policy `<meta>` in index.html with the API
 * origin. See src/lib/csp.ts. Only the development server relaxes the policy,
 * for hot module replacement.
 */
function contentSecurityPolicy(apiBaseUrl: string, development: boolean): Plugin {
  return {
    name: 'securec:content-security-policy',
    transformIndexHtml(html) {
      return applyContentSecurityPolicy(html, {
        apiBaseUrl,
        development,
        developmentSockets: [`ws://localhost:${DEV_PORT}`, `ws://127.0.0.1:${DEV_PORT}`],
      });
    },
  };
}

export default defineConfig(({ command, mode }) => {
  const env = loadEnv(mode, process.cwd(), 'VITE_');
  const development = command === 'serve' && mode === 'development';
  const apiBaseUrl = (env.VITE_API_BASE_URL ?? (development ? DEV_API_BASE_URL : '')).replace(/\/+$/, '');

  return {
    plugins: [react(), tailwindcss(), contentSecurityPolicy(apiBaseUrl, development)],
    // The backend's CORS and WebSocket origin checks allow exactly these origins by default.
    server: { host: '127.0.0.1', port: DEV_PORT, strictPort: true },
    preview: { host: '127.0.0.1', port: DEV_PORT, strictPort: true },
    build: {
      outDir: process.env.SECUREC_OUT_DIR || 'dist',
      sourcemap: false,
      target: 'es2022',
    },
    test: {
      environment: 'jsdom',
      include: ['src/**/*.test.{ts,tsx}'],
      setupFiles: ['src/test/setup.ts'],
      // The development laptop has little free memory: one worker, no parallel files.
      fileParallelism: false,
      maxWorkers: 1,
      restoreMocks: true,
    },
  };
});
