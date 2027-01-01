import source from '../clap/jarvis-clap.pyw?raw';

/** On no keyboard; the clap helper presses it to say "listen now". */
export const CLAP_KEY = 'F24';

/** Python by its makers: Windows trusts it, so it may run the helper. */
export const PYTHON_STORE_URL = 'https://apps.microsoft.com/detail/9NQ7512CXL7T';

/** The helper, set to open the Jarvis it was downloaded from. */
export function clapHelper(origin: string): string {
  if (!/^https?:\/\/[a-z0-9.-]+(:\d+)?$/i.test(origin)) throw new Error('Unexpected page address');
  return source.replace('__JARVIS_URL__', () => origin);
}

export function downloadClapHelper(): void {
  const url = URL.createObjectURL(
    new Blob([clapHelper(window.location.origin)], { type: 'application/octet-stream' }),
  );
  const link = document.createElement('a');
  link.href = url;
  link.download = 'jarvis-clap.pyw';
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

const CLAPPED_KEY = 'jarvis-clapped';

/** Remember that a clap reached this page. */
export function noteClap(): void {
  localStorage.setItem(CLAPPED_KEY, '1');
}

export const hasClapped = (): boolean => localStorage.getItem(CLAPPED_KEY) !== null;

/** True once when the clap helper opened this page. */
export function openedByClap(): boolean {
  const params = new URLSearchParams(window.location.search);
  if (!params.has('clap')) return false;
  noteClap();
  params.delete('clap');
  const rest = params.toString();
  window.history.replaceState(window.history.state, '', window.location.pathname + (rest && `?${rest}`));
  return true;
}
