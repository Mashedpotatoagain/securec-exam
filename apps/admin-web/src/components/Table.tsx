import type { ReactNode, TdHTMLAttributes, ThHTMLAttributes } from 'react';
import type { SortSpec } from '../lib/table';
import { Button } from './Button';
import { SelectField } from './Form';

/** A horizontally scrollable, bordered table. The caption names it for assistive technology. */
export function DataTable({ caption, children, className = '' }: { caption: string; children: ReactNode; className?: string }) {
  return (
    <div className={`overflow-x-auto rounded-md border border-line bg-surface ${className}`} role="region" aria-label={caption} tabIndex={0}>
      <table className="w-full border-collapse text-left text-sm">
        <caption className="sr-only">{caption}</caption>
        {children}
      </table>
    </div>
  );
}

export function Th({ children, className = '', ...rest }: ThHTMLAttributes<HTMLTableCellElement>) {
  return (
    <th
      scope="col"
      className={`border-b border-line bg-raised px-2.5 py-2 text-xs font-semibold tracking-wide whitespace-nowrap text-ink-muted ${className}`}
      {...rest}
    >
      {children}
    </th>
  );
}

export function Td({ children, className = '', ...rest }: TdHTMLAttributes<HTMLTableCellElement>) {
  return (
    <td className={`border-b border-line px-2.5 py-1.5 align-top text-ink ${className}`} {...rest}>
      {children}
    </td>
  );
}

export interface SortableThProps<K extends string> {
  sortKey: K;
  sort: SortSpec<K>;
  onSort: (key: K) => void;
  children: ReactNode;
  className?: string;
}

/** A column header that sorts when activated. `aria-sort` tells assistive technology the current order. */
export function SortableTh<K extends string>({ sortKey, sort, onSort, children, className = '' }: SortableThProps<K>) {
  const active = sort.key === sortKey;
  const direction = active ? (sort.direction === 'asc' ? 'ascending' : 'descending') : 'none';
  return (
    <th
      scope="col"
      aria-sort={direction}
      className={`border-b border-line bg-raised px-1 py-1 text-xs font-semibold tracking-wide whitespace-nowrap text-ink-muted ${className}`}
    >
      <button
        type="button"
        onClick={() => onSort(sortKey)}
        className="inline-flex items-center gap-1 rounded px-1.5 py-1 font-semibold hover:bg-neutral-bg hover:text-ink"
      >
        {children}
        <span aria-hidden="true" className={active ? 'text-ink' : 'opacity-40'}>
          {active ? (sort.direction === 'asc' ? '▲' : '▼') : '↕'}
        </span>
      </button>
    </th>
  );
}

export interface PaginationProps {
  page: number;
  pageCount: number;
  total: number;
  from: number;
  to: number;
  onPage: (page: number) => void;
  pageSize?: number;
  pageSizes?: readonly number[];
  onPageSize?: (size: number) => void;
  /** What is being counted, for the summary: "students", "incidents". */
  noun?: string;
}

export function Pagination({ page, pageCount, total, from, to, onPage, pageSize, pageSizes, onPageSize, noun = 'rows' }: PaginationProps) {
  return (
    <nav aria-label={`Pages of ${noun}`} className="mt-2 flex flex-wrap items-center justify-between gap-2 text-sm text-ink-muted">
      <p role="status" className="tabular">
        {total === 0 ? `No ${noun}` : `Showing ${from}–${to} of ${total} ${noun}`}
      </p>
      <div className="flex flex-wrap items-center gap-2">
        {pageSizes && onPageSize && pageSize ? (
          <SelectField
            label="Rows per page"
            hideLabel
            value={String(pageSize)}
            onChange={(event) => onPageSize(Number(event.target.value))}
            options={pageSizes.map((size) => ({ value: String(size), label: `${size} per page` }))}
          />
        ) : null}
        <Button size="sm" onClick={() => onPage(page - 1)} disabled={page <= 1}>
          Previous
        </Button>
        <span className="tabular">
          Page {page} of {pageCount}
        </span>
        <Button size="sm" onClick={() => onPage(page + 1)} disabled={page >= pageCount}>
          Next
        </Button>
      </div>
    </nav>
  );
}
