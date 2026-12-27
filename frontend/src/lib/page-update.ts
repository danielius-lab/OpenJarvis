import { useAppStore } from './store';
import { useTalkStore } from './talk';

/** The main script named in a page; its name changes with every build. */
export function mainScript(html: string): string | null {
  return html.match(/\/assets\/index-[\w-]+\.js/)?.[0] ?? null;
}

/** Whether reloading now would interrupt or lose something. */
function busy(): boolean {
  const draft = [...document.querySelectorAll('textarea')].some((el) => el.value !== '');
  const { live, state } = useTalkStore.getState();
  return draft || live || state !== 'idle' || useAppStore.getState().streamState.isStreaming;
}

/** Reload the page once the server has a newer version of it. */
export async function reloadIfUpdated(
  current: string | null,
  reload: () => void = () => window.location.reload(),
): Promise<void> {
  try {
    const res = await fetch('/', { cache: 'no-store' });
    const latest = res.ok ? mainScript(await res.text()) : null;
    if (current && latest && latest !== current && !busy()) reload();
  } catch {
    // The server is restarting; the next check will find it.
  }
}

/** Keep an open page on the newest version. */
export function watchForUpdates(): void {
  const current = mainScript(document.documentElement.outerHTML);
  if (current) window.setInterval(() => void reloadIfUpdated(current), 30_000);
}
