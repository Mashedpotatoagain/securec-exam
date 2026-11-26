import { useEffect, useState } from 'react';

/** The current time, refreshed on an interval, so "12 s ago" keeps moving. */
export function useNow(intervalMs = 5000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), intervalMs);
    return () => window.clearInterval(timer);
  }, [intervalMs]);
  return now;
}

/** Sets the document title while the component is mounted. */
export function useDocumentTitle(title: string): void {
  useEffect(() => {
    const previous = document.title;
    document.title = title ? `${title} – SecureC Exam` : 'SecureC Exam portal';
    return () => {
      document.title = previous;
    };
  }, [title]);
}
