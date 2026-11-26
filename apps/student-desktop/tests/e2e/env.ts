import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));

export const APP_DIR = path.resolve(here, '..', '..');
export const REPO = path.resolve(APP_DIR, '..', '..');
export const PYTHON = path.join(REPO, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');
export const PORT = 8765;
export const SERVER = `http://127.0.0.1:${PORT}`;
export const API = `${SERVER}/api/v1`;
export const STATE_FILE = path.join(os.tmpdir(), 'securec-e2e-state.json');
export const STAFF_PASSWORD = 'Demo-Password-2026!';
export const ACCESS_CODE = 'DEMO26';
