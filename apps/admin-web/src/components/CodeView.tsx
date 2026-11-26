import { useMemo } from 'react';
import { describeRanges, highlightedLines, splitLines, type LineRange } from '../lib/lines';

export interface CodeViewProps {
  source: string;
  /** Names the listing for assistive technology, for example "CS001, question 2". */
  label: string;
  /** Inclusive one-based line ranges to mark. */
  highlight?: readonly LineRange[];
  /** What a marked line means, for the legend: "matching lines". */
  highlightLabel?: string;
  maxHeightClass?: string;
}

/**
 * Source code as plain text with line numbers.
 *
 * The code is a student's submission: it is only ever placed in text nodes,
 * never parsed as markup. Marked lines get a background, a bar in the gutter
 * and a written list of the ranges, so the marking does not rely on colour.
 */
export function CodeView({ source, label, highlight = [], highlightLabel = 'Marked lines', maxHeightClass = 'max-h-[28rem]' }: CodeViewProps) {
  const lines = useMemo(() => splitLines(source), [source]);
  const marked = useMemo(() => highlightedLines(highlight), [highlight]);

  if (source.length === 0) {
    return <p className="rounded-md border border-dashed border-line-strong px-3 py-4 text-sm text-ink-muted">This file is empty.</p>;
  }

  return (
    <figure className="m-0">
      {highlight.length > 0 ? (
        <figcaption className="mb-1 text-xs text-ink-muted">
          {highlightLabel}: {describeRanges(highlight)}
        </figcaption>
      ) : null}
      <div
        className={`overflow-auto rounded-md border border-line bg-raised ${maxHeightClass}`}
        role="region"
        aria-label={`Source code: ${label}`}
        tabIndex={0}
      >
        <pre className="m-0 min-w-max py-1 font-mono text-xs leading-5 text-ink">
          <code>
            {lines.map((line, index) => {
              const number = index + 1;
              const isMarked = marked.has(number);
              return (
                <span key={number} className={`flex ${isMarked ? 'bg-mark' : ''}`}>
                  <span aria-hidden="true" className={`w-1 shrink-0 ${isMarked ? 'bg-ink' : ''}`} />
                  <span aria-hidden="true" className="tabular w-11 shrink-0 pr-3 text-right text-ink-muted select-none">
                    {number}
                  </span>
                  <span className="pr-3 whitespace-pre">{line.length > 0 ? line : ' '}</span>
                  {'\n'}
                </span>
              );
            })}
          </code>
        </pre>
      </div>
    </figure>
  );
}
