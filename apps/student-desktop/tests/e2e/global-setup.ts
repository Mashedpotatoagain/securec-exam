import { type ChildProcess, spawn, spawnSync } from 'node:child_process';
import { mkdtempSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';

import { API, PORT, PYTHON, REPO, SERVER, STATE_FILE } from './env';

function start(command: string, args: string[], cwd: string, env: NodeJS.ProcessEnv, log: string): ChildProcess {
  const child = spawn(command, args, { cwd, env: { ...process.env, ...env }, stdio: ['ignore', 'pipe', 'pipe'], windowsHide: true });
  const chunks: string[] = [];
  const keep = (data: Buffer) => {
    chunks.push(data.toString());
    if (chunks.length > 400) chunks.shift();
    writeFileSync(log, chunks.join(''));
  };
  child.stdout?.on('data', keep);
  child.stderr?.on('data', keep);
  return child;
}

async function waitFor(check: () => Promise<boolean>, what: string, timeoutMs: number): Promise<void> {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (await check().catch(() => false)) return;
    await new Promise((resolve) => setTimeout(resolve, 500));
  }
  throw new Error(`timed out waiting for ${what}`);
}

export default async function globalSetup(): Promise<void> {
  const work = mkdtempSync(path.join(os.tmpdir(), 'securec-e2e-'));
  const backendDir = path.join(REPO, 'services', 'backend');
  const backendEnv: NodeJS.ProcessEnv = {
    SECUREC_ENV: 'development',
    SECUREC_DEMO_MODE: '1',
    SECUREC_AUTO_CREATE_SCHEMA: '1',
    SECUREC_DATABASE_URL: `sqlite:///${path.join(work, 'e2e.sqlite3').replace(/\\/g, '/')}`,
    SECUREC_ALLOWED_EMAIL_DOMAINS: '',
    SECUREC_RUN_SCHEDULER: '1',
    SECUREC_LOG_LEVEL: 'WARNING',
    SECUREC_REDIS_URL: '',
  };

  const seeded = spawnSync(PYTHON, ['-m', 'app.cli', 'reset-demo', '--yes'], { cwd: backendDir, env: { ...process.env, ...backendEnv }, encoding: 'utf8' });
  if (seeded.status !== 0) throw new Error(`could not seed the demonstration data:\n${seeded.stdout}\n${seeded.stderr}`);

  const backend = start(
    PYTHON,
    ['-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', String(PORT), '--log-level', 'warning'],
    backendDir,
    backendEnv,
    path.join(work, 'backend.log'),
  );
  await waitFor(async () => (await fetch(`${API}/health`)).ok, 'the backend', 60_000);

  // A real worker using the development runner (no isolation) and whatever C compiler this machine has.
  const worker = start(
    PYTHON,
    ['-m', 'worker'],
    path.join(REPO, 'services', 'execution-worker'),
    {
      SECUREC_ENV: 'development',
      SECUREC_SANDBOX: 'dev-unsafe',
      SECUREC_ALLOW_UNSAFE_DEV_RUNNER: '1',
      SECUREC_INTERNAL_API_URL: SERVER,
      SECUREC_WORKER_CONCURRENCY: '1',
      SECUREC_WORKER_ID: 'e2e-worker',
    },
    path.join(work, 'worker.log'),
  );
  // The worker runs its self-test before it reports itself available.
  await waitFor(
    async () => {
      const ready = (await (await fetch(`${API}/health/ready`)).json()) as { data: { workers: number } };
      return ready.data.workers > 0;
    },
    'the compile worker (it self-tests first)',
    240_000,
  );

  writeFileSync(STATE_FILE, JSON.stringify({ work, pids: [backend.pid, worker.pid] }));
}
