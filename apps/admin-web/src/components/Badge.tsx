import type { ReactNode } from 'react';
import type { Described, Tone } from '../lib/labels';

const TONES: Record<Tone, string> = {
  neutral: 'bg-neutral-bg text-neutral-fg',
  info: 'bg-info-bg text-info-fg',
  success: 'bg-success-bg text-success-fg',
  warning: 'bg-warning-bg text-warning-fg',
  danger: 'bg-danger-bg text-danger-fg',
};

/**
 * A shape per tone, so the meaning does not depend on telling colours apart.
 * The words in the badge always carry the status; the glyph only reinforces it.
 */
const GLYPHS: Record<Tone, string> = {
  neutral: '○', // ○
  info: '◆', // ◆
  success: '●', // ●
  warning: '▲', // ▲
  danger: '■', // ■
};

export function Badge({ tone = 'neutral', children, glyph = true }: { tone?: Tone; children: ReactNode; glyph?: boolean }) {
  return (
    <span className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-xs font-medium whitespace-nowrap ${TONES[tone]}`}>
      {glyph ? (
        <span aria-hidden="true" className="text-[0.6rem] leading-none">
          {GLYPHS[tone]}
        </span>
      ) : null}
      <span>{children}</span>
    </span>
  );
}

export function StatusBadge({ status }: { status: Described }) {
  return <Badge tone={status.tone}>{status.label}</Badge>;
}

export function toneTextClass(tone: Tone): string {
  return TONES[tone];
}
