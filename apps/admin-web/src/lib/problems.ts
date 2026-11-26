/**
 * Turns the `details` of an API error into lines a person can read.
 *
 * The server uses three shapes: a list of strings (policy and limit
 * validation), a list of `{field, problem}` (request validation), and an
 * object with context. Anything else is ignored rather than guessed at.
 */
export function problemsFromDetails(details: unknown): string[] {
  if (!Array.isArray(details)) return [];
  const out: string[] = [];
  for (const item of details) {
    if (typeof item === 'string') {
      if (item.trim()) out.push(item);
    } else if (item && typeof item === 'object') {
      const { field, problem } = item as { field?: unknown; problem?: unknown };
      if (typeof problem === 'string' && problem.trim()) {
        out.push(typeof field === 'string' && field ? `${field}: ${problem}` : problem);
      }
    }
  }
  return out;
}
