import source from '../clap/JarvisClap.cs?raw';
import installer from '../clap/installer.cmd?raw';

/** On no keyboard; the clap helper presses it to say "listen now". */
export const CLAP_KEY = 'F24';

/**
 * One file that is both a Windows script and the program it builds, so there is
 * nothing else to download. Windows needs its own line endings to read it.
 */
export function clapInstaller(origin: string): string {
  if (!/^https?:\/\/[a-z0-9.-]+(:\d+)?$/i.test(origin)) throw new Error('Unexpected page address');
  return (installer.replace('__JARVIS_URL__', () => origin) + source).replace(/\r?\n/g, '\r\n');
}

export function downloadClapInstaller(): void {
  const url = URL.createObjectURL(
    new Blob([clapInstaller(window.location.origin)], { type: 'application/octet-stream' }),
  );
  const link = document.createElement('a');
  link.href = url;
  link.download = 'jarvis-clap.cmd';
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

/** True once when the clap helper opened this page. */
export function openedByClap(): boolean {
  const params = new URLSearchParams(window.location.search);
  if (!params.has('clap')) return false;
  params.delete('clap');
  const rest = params.toString();
  window.history.replaceState(window.history.state, '', window.location.pathname + (rest && `?${rest}`));
  return true;
}
