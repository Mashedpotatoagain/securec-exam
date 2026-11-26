/**
 * Saving a file from memory.
 *
 * Exports are fetched with the bearer header and handed to the browser through
 * an object URL, so no token ever appears in an address the browser, a proxy
 * or the history could record.
 */

/** The file name from a Content-Disposition header, without any path. */
export function fileNameFromDisposition(header: string | null | undefined): string | null {
  if (!header) return null;
  const extended = /filename\*\s*=\s*(?:UTF-8|utf-8)''([^;]+)/.exec(header);
  let name: string | null = null;
  if (extended?.[1]) {
    try {
      name = decodeURIComponent(extended[1].trim());
    } catch {
      name = null;
    }
  }
  if (!name) {
    const plain = /filename\s*=\s*(?:"([^"]*)"|([^;]+))/.exec(header);
    name = (plain?.[1] ?? plain?.[2] ?? '').trim() || null;
  }
  if (!name) return null;
  const base = name.split(/[\\/]/).pop() ?? '';
  // Strip control characters and leading dots: the name becomes a file on the user's disk.
  const safe = base.replace(/[\u0000-\u001f\u007f<>:"|?*]/g, '').replace(/^\.+/, '');
  return safe || null;
}

export function saveBlob(blob: Blob, fileName: string): void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = fileName;
  link.rel = 'noopener';
  link.hidden = true;
  document.body.appendChild(link);
  link.click();
  link.remove();
  // Give the browser a moment to start reading before the URL is released.
  window.setTimeout(() => URL.revokeObjectURL(url), 30_000);
}

const BYTE_ORDER_MARK = String.fromCharCode(0xfeff);

export function saveText(text: string, fileName: string, mediaType = 'text/csv;charset=utf-8'): void {
  // A byte order mark makes spreadsheet programs read the file as UTF-8.
  saveBlob(new Blob([BYTE_ORDER_MARK, text], { type: mediaType }), fileName);
}
