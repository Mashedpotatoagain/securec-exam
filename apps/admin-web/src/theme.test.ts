/**
 * Contrast of the colour tokens, computed from index.css itself.
 *
 * WCAG 2.1 AA asks for 4.5:1 between text and its background and 3:1 for the
 * boundary of a control. Each pair below is one the components really use, in
 * the light and the dark scheme.
 */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';

const css = readFileSync(resolve(process.cwd(), 'src/index.css'), 'utf-8');

function tokens(block: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const match of block.matchAll(/--c-([a-z-]+):\s*(#[0-9a-fA-F]{6})\s*;/g)) out[match[1]!] = match[2]!;
  return out;
}

const darkStart = css.indexOf('@media (prefers-color-scheme: dark)');
const themeStart = css.indexOf('@theme');
const light = tokens(css.slice(0, darkStart));
const dark = tokens(css.slice(darkStart, themeStart));

function luminance(hex: string): number {
  const channel = (offset: number) => {
    const value = Number.parseInt(hex.slice(offset, offset + 2), 16) / 255;
    return value <= 0.03928 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * channel(1) + 0.7152 * channel(3) + 0.0722 * channel(5);
}

function contrast(a: string, b: string): number {
  const [high, low] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [number, number];
  return (high + 0.05) / (low + 0.05);
}

/** [text token, background token] pairs used for body text, labels, links, buttons and badges. */
const TEXT_PAIRS: [string, string][] = [
  ['ink', 'canvas'],
  ['ink', 'surface'],
  ['ink', 'raised'],
  ['ink', 'neutral-bg'],
  ['ink', 'mark'],
  ['ink-muted', 'canvas'],
  ['ink-muted', 'surface'],
  ['ink-muted', 'raised'],
  ['ink-muted', 'neutral-bg'],
  ['ink-muted', 'mark'],
  ['link', 'canvas'],
  ['link', 'surface'],
  ['link', 'raised'],
  ['accent-ink', 'accent'],
  ['accent-ink', 'accent-hover'],
  ['danger-solid-ink', 'danger-solid'],
  ['danger-solid-ink', 'danger-solid-hover'],
  ['neutral-fg', 'neutral-bg'],
  ['info-fg', 'info-bg'],
  ['success-fg', 'success-bg'],
  ['warning-fg', 'warning-bg'],
  ['danger-fg', 'danger-bg'],
  // Coloured text placed straight on a surface: field errors, roster problems, "Saved".
  ['danger-fg', 'surface'],
  ['warning-fg', 'surface'],
  ['success-fg', 'surface'],
  ['info-fg', 'surface'],
];

/** [boundary or indicator token, adjacent background token] pairs: input borders, focus rings, the tab underline. */
const BOUNDARY_PAIRS: [string, string][] = [
  ['line-strong', 'surface'],
  ['line-strong', 'canvas'],
  ['line-strong', 'raised'],
  ['focus', 'surface'],
  ['focus', 'canvas'],
  ['focus', 'raised'],
  ['accent', 'canvas'],
  ['accent', 'surface'],
];

describe.each([
  ['light', light],
  ['dark', dark],
])('%s scheme', (_name, scheme) => {
  it('defines every token', () => {
    for (const [a, b] of [...TEXT_PAIRS, ...BOUNDARY_PAIRS]) {
      expect(scheme[a], `--c-${a}`).toMatch(/^#[0-9a-f]{6}$/i);
      expect(scheme[b], `--c-${b}`).toMatch(/^#[0-9a-f]{6}$/i);
    }
  });

  it.each(TEXT_PAIRS)('%s on %s meets 4.5:1', (text, background) => {
    expect(contrast(scheme[text]!, scheme[background]!)).toBeGreaterThanOrEqual(4.5);
  });

  it.each(BOUNDARY_PAIRS)('%s against %s meets 3:1', (boundary, background) => {
    expect(contrast(scheme[boundary]!, scheme[background]!)).toBeGreaterThanOrEqual(3);
  });
});

describe('the two schemes', () => {
  it('define the same tokens, so nothing falls back to the light value in the dark', () => {
    expect(Object.keys(dark).sort()).toEqual(Object.keys(light).sort());
  });

  it('are actually different', () => {
    expect(light.canvas).not.toBe(dark.canvas);
    expect(luminance(light.canvas!)).toBeGreaterThan(0.8);
    expect(luminance(dark.canvas!)).toBeLessThan(0.05);
  });

  it('has the luminance formula right', () => {
    expect(contrast('#000000', '#ffffff')).toBeCloseTo(21, 5);
    expect(contrast('#777777', '#ffffff')).toBeCloseTo(4.48, 1);
  });
});
