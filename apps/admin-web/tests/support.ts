import { expect, type APIRequestContext, type ConsoleMessage, type Page } from '@playwright/test';
import { createHash, randomBytes } from 'node:crypto';

export const API = 'http://127.0.0.1:8000/api/v1';
export const PASSWORD = 'Demo-Password-2026!';
export const EXAM = 'Practice Examination';
export const ACCESS_CODE = 'DEMO26';

/** Collects anything that would mean the Content Security Policy blocked the portal, or that the page crashed. */
export function watchForProblems(page: Page): string[] {
  const problems: string[] = [];
  page.on('console', (message: ConsoleMessage) => {
    if (message.type() === 'error' && /Content Security Policy|Refused to/i.test(message.text())) problems.push(message.text());
  });
  page.on('pageerror', (error) => problems.push(`Uncaught: ${error.message}`));
  return problems;
}

export async function signIn(page: Page, email: string, password: string = PASSWORD): Promise<void> {
  await page.goto('/signin');
  await expect(page.getByRole('heading', { name: 'Sign in to SecureC Exam' })).toBeVisible();
  await page.getByLabel('Email').fill(email);
  await page.getByLabel('Password').fill(password);
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
}

export async function signInToExaminations(page: Page, email: string): Promise<void> {
  await signIn(page, email);
  await expect(page.getByRole('heading', { name: 'Examinations', level: 1 })).toBeVisible();
}

export function tabs(page: Page) {
  return page.getByRole('navigation', { name: 'Examination sections' });
}

export async function openExam(page: Page, name: string = EXAM): Promise<void> {
  await page.getByRole('link', { name, exact: true }).click();
  await expect(page.getByRole('heading', { name, level: 1 })).toBeVisible();
}

export async function openTab(page: Page, name: string): Promise<void> {
  await tabs(page).getByRole('link', { name, exact: true }).click();
}

const PREFLIGHT_CHECKS = [
  'operating_system',
  'server_connectivity',
  'clock_sync',
  'kiosk_mode',
  'focus_monitoring',
  'foreground_detection',
  'paste_guard',
  'content_protection',
  'virtual_machine',
  'remote_access',
  'prohibited_apps',
  'display_configuration',
  'recovery_storage',
  'disk_space',
  'accessibility',
];

const token = () => randomBytes(12).toString('hex');
const sha256 = (text: string) => createHash('sha256').update(text).digest('hex');

export interface PaperQuestion {
  id: string;
  title: string;
  label: string;
}

/**
 * A student, driven through the public API exactly as the desktop application
 * would: sign in with an examination credential, join, pass the checks, enter.
 * The demonstration data gives every student the credential `DEMO-<roll>`.
 */
export class Student {
  sessionId = '';
  private accessToken = '';
  private readonly instance = token();
  private readonly launch = token();
  private readonly revisions = new Map<string, number>();

  constructor(
    private readonly request: APIRequestContext,
    readonly roll: string,
  ) {}

  private async call<T>(method: 'get' | 'post', path: string, data?: unknown): Promise<T> {
    const response = await this.request[method](`${API}${path}`, {
      headers: this.accessToken ? { Authorization: `Bearer ${this.accessToken}` } : {},
      data,
    });
    expect(response.ok(), `${method.toUpperCase()} ${path} answered ${response.status()}: ${await response.text()}`).toBe(true);
    return ((await response.json()) as { data: T }).data;
  }

  /** Sign in, join, pass preflight, acknowledge the policy and enter. Returns the session state. */
  async enter(): Promise<string> {
    const login = await this.call<{ access_token: string }>('post', '/auth/student/credential-login', {
      identifier: this.roll,
      credential: `DEMO-${this.roll}`,
      client_instance_id: this.instance,
    });
    this.accessToken = login.access_token;
    const joined = await this.call<{ session_id: string }>('post', '/sessions/join', {
      access_code: ACCESS_CODE,
      client_instance_id: this.instance,
      client_launch_id: this.launch,
      platform: 'windows',
      os_version: 'Windows 11',
      app_version: '0.1.0',
    });
    this.sessionId = joined.session_id;
    const preflight = await this.call<{ passed: boolean }>('post', `/sessions/${this.sessionId}/preflight`, {
      checks: PREFLIGHT_CHECKS.map((key) => ({ key, status: 'SUPPORTED_ACTIVE', detail: '', data: {} })),
    });
    expect(preflight.passed).toBe(true);
    await this.call('post', `/sessions/${this.sessionId}/acknowledge-policy`);
    const entered = await this.call<{ state: string }>('post', `/sessions/${this.sessionId}/enter-waiting-room`);
    return entered.state;
  }

  paper(): Promise<PaperQuestion[]> {
    return this.call<PaperQuestion[]>('get', `/sessions/${this.sessionId}/paper`);
  }

  private nextRevision(questionId: string): number {
    const next = (this.revisions.get(questionId) ?? 0) + 1;
    this.revisions.set(questionId, next);
    return next;
  }

  async save(questionId: string, source: string): Promise<void> {
    await this.call('post', `/sessions/${this.sessionId}/revisions`, {
      items: [{ question_id: questionId, revision_no: this.nextRevision(questionId), source, sha256: sha256(source), origin: 'ONLINE' }],
    });
  }

  async heartbeat(): Promise<void> {
    await this.call('post', `/sessions/${this.sessionId}/heartbeat`, { client_instance_id: this.instance, active_edit_ms: 4000 });
  }

  async event(category: string, confidence = 'HIGH'): Promise<void> {
    await this.call('post', `/sessions/${this.sessionId}/events`, {
      events: [
        {
          client_event_id: token(),
          category,
          occurred_at: new Date().toISOString(),
          confidence,
          detection_source: 'e2e-test',
          details: { window_title: '<b>not markup</b>' },
        },
      ],
    });
  }

  async askForHelp(message: string): Promise<void> {
    await this.call('post', `/sessions/${this.sessionId}/assistance`, { message });
  }

  async submit(sources: Record<string, string>): Promise<void> {
    await this.call('post', `/sessions/${this.sessionId}/submit`, {
      idempotency_key: randomBytes(16).toString('hex'),
      final_sources: Object.entries(sources).map(([questionId, source]) => ({
        question_id: questionId,
        revision_no: this.nextRevision(questionId),
        source,
        sha256: sha256(source),
      })),
    });
  }
}

/** Two solutions with the same structure and different names, so the similarity analysis has something to find. */
export const SOLUTION_ONE = `#include <stdio.h>

int total_of(int count) {
    int total = 0;
    for (int index = 0; index < count; index++) {
        int value = 0;
        if (scanf("%d", &value) != 1) {
            return -1;
        }
        if (value > 0) {
            total += value;
        } else {
            total -= value;
        }
    }
    return total;
}

int main(void) {
    int count = 0;
    if (scanf("%d", &count) != 1) {
        return 1;
    }
    printf("%d\\n", total_of(count));
    return 0;
}
`;

export const SOLUTION_TWO = `#include <stdio.h>

/* my own work */
int add_up(int n) {
    int sum = 0;
    for (int i = 0; i < n; i++) {
        int x = 0;
        if (scanf("%d", &x) != 1) {
            return -1;
        }
        if (x > 0) {
            sum += x;
        } else {
            sum -= x;
        }
    }
    return sum;
}

int main(void) {
    int n = 0;
    if (scanf("%d", &n) != 1) {
        return 1;
    }
    printf("%d\\n", add_up(n));
    return 0;
}
`;
