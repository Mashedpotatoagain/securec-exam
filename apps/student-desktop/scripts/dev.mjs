// Development launcher: Vite dev server for the renderer, then Electron.
//
//   npm run dev -w @securec/student-desktop
//
// Set SECUREC_SERVER_URL to point at a backend (default http://127.0.0.1:8000).

import { spawn } from 'node:child_process';
import { createRequire } from 'node:module';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { createServer } from 'vite';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const require = createRequire(import.meta.url);

const server = await createServer({ root, server: { host: '127.0.0.1', port: 5174, strictPort: true } });
await server.listen();
const origin = `http://127.0.0.1:${server.config.server.port}`;
console.log(`renderer dev server: ${origin}`);

await import('./build-main.mjs');

const electron = require('electron');
const child = spawn(electron, ['.'], {
  cwd: root,
  stdio: 'inherit',
  env: {
    ...process.env,
    SECUREC_DEV_SERVER_URL: origin,
    SECUREC_SERVER_URL: process.env.SECUREC_SERVER_URL ?? 'http://127.0.0.1:8000',
  },
});
child.on('exit', async (code) => {
  await server.close();
  process.exit(code ?? 0);
});
