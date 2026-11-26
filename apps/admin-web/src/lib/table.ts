/** Generic sorting and pagination for tables held in memory. */

export type SortDirection = 'asc' | 'desc';

export interface SortSpec<K extends string = string> {
  key: K;
  direction: SortDirection;
}

function isMissing(value: unknown): boolean {
  return value === null || value === undefined || value === '';
}

const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' });

/** Ascending comparison of two present values: numbers numerically, text naturally ("CS2" before "CS10"). */
export function compareValues(a: unknown, b: unknown): number {
  if (typeof a === 'number' && typeof b === 'number') return a - b;
  if (typeof a === 'boolean' && typeof b === 'boolean') return Number(a) - Number(b);
  return collator.compare(String(a), String(b));
}

/**
 * A stable sort that keeps rows without a value at the end in both directions,
 * so "sort by last activity, newest first" never starts with a page of blanks.
 */
export function sortRows<T>(rows: readonly T[], accessor: (row: T) => unknown, direction: SortDirection = 'asc'): T[] {
  const sign = direction === 'desc' ? -1 : 1;
  return rows
    .map((row, index) => ({ row, index, value: accessor(row) }))
    .sort((left, right) => {
      const leftMissing = isMissing(left.value);
      const rightMissing = isMissing(right.value);
      if (leftMissing || rightMissing) {
        if (leftMissing && rightMissing) return left.index - right.index;
        return leftMissing ? 1 : -1;
      }
      return sign * compareValues(left.value, right.value) || left.index - right.index;
    })
    .map((entry) => entry.row);
}

/** Clicking the sorted column reverses it; clicking another column sorts it ascending. */
export function nextSort<K extends string>(current: SortSpec<K>, key: K): SortSpec<K> {
  if (current.key === key) return { key, direction: current.direction === 'asc' ? 'desc' : 'asc' };
  return { key, direction: 'asc' };
}

export interface PageSlice<T> {
  items: T[];
  /** The page actually shown: a request beyond the last page is clamped to it. */
  page: number;
  pageSize: number;
  pageCount: number;
  total: number;
  /** One-based positions of the first and last row shown; both 0 when there are no rows. */
  from: number;
  to: number;
}

export function paginate<T>(rows: readonly T[], page: number, pageSize: number): PageSlice<T> {
  const size = Math.max(1, Math.floor(pageSize) || 1);
  const total = rows.length;
  const pageCount = Math.max(1, Math.ceil(total / size));
  const current = Math.min(Math.max(1, Math.floor(page) || 1), pageCount);
  const start = (current - 1) * size;
  const items = rows.slice(start, start + size);
  return {
    items,
    page: current,
    pageSize: size,
    pageCount,
    total,
    from: total === 0 ? 0 : start + 1,
    to: start + items.length,
  };
}

/** The same summary for a page that the server sliced. */
export function describeServerPage(page: number, pageSize: number, total: number, shown: number) {
  const pageCount = Math.max(1, Math.ceil(total / Math.max(1, pageSize)));
  const from = total === 0 || shown === 0 ? 0 : (page - 1) * pageSize + 1;
  return { page, pageSize, pageCount, total, from, to: from === 0 ? 0 : from + shown - 1 };
}

/** Case-insensitive "contains" over several fields. An empty query matches everything. */
export function matchesQuery(query: string, ...fields: (string | null | undefined)[]): boolean {
  const needle = query.trim().toLowerCase();
  if (!needle) return true;
  return fields.some((field) => (field ?? '').toLowerCase().includes(needle));
}
