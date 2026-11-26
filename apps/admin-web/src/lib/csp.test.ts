import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { applyContentSecurityPolicy, connectSources, CONNECT_PLACEHOLDER, extractPolicy, parsePolicy } from './csp';

/** The real page, so the test fails if someone weakens the policy in index.html. */
const INDEX_HTML = readFileSync(resolve(process.cwd(), 'index.html'), 'utf-8');

function build(apiBaseUrl: string, development = false) {
  const html = applyContentSecurityPolicy(INDEX_HTML, {
    apiBaseUrl,
    development,
    developmentSockets: ['ws://localhost:5173', 'ws://127.0.0.1:5173'],
  });
  const policy = extractPolicy(html);
  if (!policy) throw new Error('index.html has no Content-Security-Policy meta element');
  return { html, policy, directives: parsePolicy(policy) };
}

describe('connect sources', () => {
  it('lists the API origin over HTTP and WebSocket', () => {
    expect(connectSources('http://127.0.0.1:8000')).toBe('http://127.0.0.1:8000 ws://127.0.0.1:8000');
    expect(connectSources('https://exam.example.edu')).toBe('https://exam.example.edu wss://exam.example.edu');
    expect(connectSources('https://exam.example.edu:8443/some/path')).toBe('https://exam.example.edu:8443 wss://exam.example.edu:8443');
  });

  it('adds nothing when the API shares the origin', () => {
    expect(connectSources('')).toBe('');
  });

  it('rejects a base that is not http or https', () => {
    expect(() => connectSources('javascript:alert(1)')).toThrow();
    expect(() => connectSources('ftp://exam.example.edu')).toThrow();
  });
});

describe('the policy in index.html', () => {
  it('leaves no placeholder behind, anywhere in the page', () => {
    expect(INDEX_HTML).toContain(CONNECT_PLACEHOLDER);
    expect(build('http://127.0.0.1:8000').html).not.toContain(CONNECT_PLACEHOLDER);
    expect(build('').html).not.toContain(CONNECT_PLACEHOLDER);
  });

  it('limits connections to this origin and the API origin, including its WebSocket', () => {
    expect(build('https://exam.example.edu').directives['connect-src']).toEqual(["'self'", 'https://exam.example.edu', 'wss://exam.example.edu']);
    expect(build('http://127.0.0.1:8000').directives['connect-src']).toEqual(["'self'", 'http://127.0.0.1:8000', 'ws://127.0.0.1:8000']);
    expect(build('').directives['connect-src']).toEqual(["'self'"]);
  });

  it('allows scripts and styles from this origin only in a production build', () => {
    const { directives, policy } = build('https://exam.example.edu');
    expect(directives['default-src']).toEqual(["'none'"]);
    expect(directives['script-src']).toEqual(["'self'"]);
    expect(directives['style-src']).toEqual(["'self'"]);
    expect(directives['object-src']).toEqual(["'none'"]);
    expect(directives['base-uri']).toEqual(["'none'"]);
    expect(directives['form-action']).toEqual(["'self'"]);
    expect(policy).not.toContain('unsafe-inline');
    expect(policy).not.toContain('unsafe-eval');
    expect(policy).not.toContain('*');
    expect(policy).not.toMatch(/https?:\/\/(?!exam\.example\.edu)/);
  });

  it('relaxes scripts and styles for the development server only', () => {
    const { directives } = build('http://127.0.0.1:8000', true);
    expect(directives['script-src']).toEqual(["'self'", "'unsafe-inline'"]);
    expect(directives['style-src']).toEqual(["'self'", "'unsafe-inline'"]);
    expect(directives['connect-src']).toEqual(["'self'", 'ws://localhost:5173', 'ws://127.0.0.1:5173', 'http://127.0.0.1:8000', 'ws://127.0.0.1:8000']);
    expect(directives['default-src']).toEqual(["'none'"]);
  });

  it('loads no script, style or font from another origin', () => {
    const external = INDEX_HTML.match(/(?:src|href)="(?:https?:)?\/\/[^"]*"/g);
    expect(external).toBeNull();
    // No inline script: the only script element points at a file.
    const scripts = INDEX_HTML.match(/<script\b[^>]*>/g) ?? [];
    expect(scripts).toHaveLength(1);
    expect(scripts[0]).toContain('src="/src/main.tsx"');
    expect(INDEX_HTML).not.toMatch(/<style\b/);
    expect(INDEX_HTML).not.toMatch(/\son[a-z]+=/);
  });

  it('refuses to build a page whose policy lost its placeholder', () => {
    expect(() => applyContentSecurityPolicy('<html></html>', { apiBaseUrl: '' })).toThrow(/Content Security Policy/);
  });
});
