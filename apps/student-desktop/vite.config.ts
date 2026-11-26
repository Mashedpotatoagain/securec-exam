import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

// The renderer is served from app://securec/ in the packaged application, so
// every asset reference must be relative.
export default defineConfig({
  base: './',
  plugins: [react()],
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    target: 'chrome130',
    sourcemap: false,
    chunkSizeWarningLimit: 4000,
  },
  worker: { format: 'es' },
  server: { host: '127.0.0.1', port: 5174, strictPort: true },
});
