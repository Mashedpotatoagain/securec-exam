/** Line-range helpers for showing source code with matching regions marked. */
import type { SimilarityRegion } from '../types/api';

export type LineRange = readonly [number, number];

/** Split source into lines the way an editor numbers them. A trailing newline does not add a line. */
export function splitLines(source: string): string[] {
  const lines = source.replace(/\r\n?/g, '\n').split('\n');
  if (lines.length > 1 && lines[lines.length - 1] === '') lines.pop();
  return lines;
}

/** One-based line numbers covered by any of the ranges. Ranges are inclusive. */
export function highlightedLines(ranges: readonly (LineRange | null | undefined)[]): Set<number> {
  const lines = new Set<number>();
  for (const range of ranges) {
    if (!range) continue;
    const [first, last] = range;
    if (!Number.isInteger(first) || !Number.isInteger(last)) continue;
    // Guard against a malformed range making the page build a huge set.
    for (let line = Math.max(1, first); line <= Math.min(last, first + 5000); line += 1) lines.add(line);
  }
  return lines;
}

export function regionsFor(regions: readonly SimilarityRegion[], side: 'a' | 'b'): LineRange[] {
  return regions.map((region) => region[side]).filter((range): range is [number, number] => Array.isArray(range));
}

export function describeRange([first, last]: LineRange): string {
  return first === last ? `${first}` : `${first}–${last}`;
}

export function describeRanges(ranges: readonly LineRange[]): string {
  if (ranges.length === 0) return 'none';
  return ranges.map(describeRange).join(', ');
}

export interface RegionPair {
  /** Position in the report, from 1. */
  number: number;
  a: LineRange;
  b: LineRange;
}

/**
 * The regions as pairs: the lines of `a` in a region correspond to the lines
 * of `b` in the same region. A region without both sides is not a pair and is
 * left out.
 */
export function regionPairs(regions: readonly SimilarityRegion[]): RegionPair[] {
  const pairs: RegionPair[] = [];
  for (const region of regions) {
    if (Array.isArray(region.a) && Array.isArray(region.b)) pairs.push({ number: pairs.length + 1, a: region.a, b: region.b });
  }
  return pairs;
}
