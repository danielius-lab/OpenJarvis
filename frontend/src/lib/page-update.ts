import { create } from 'zustand';
import { useAppStore } from './store';
import { useTalkStore } from './talk';
import { fetchUpdateInfo } from './update-status';

/** What the page tells the user about a newer version. */
export const usePageUpdateStore = create<{
  /** This page is old, and reloading now would interrupt something. */
  ready: boolean;
  /** The server is still installing a newer version. */
  installing: boolean;
}>(() => ({ ready: false, installing: false }));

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

/** Whether the server has a newer page than this one; throws if it is away. */
export async function pageOutdated(): Promise<boolean> {
  const res = await fetch('/', { cache: 'no-store' });
  if (!res.ok) throw new Error(`error ${res.status}`);
  const current = mainScript(document.documentElement.outerHTML);
  const latest = mainScript(await res.text());
  return Boolean(current && latest && latest !== current);
}

/** Reload the page once the server has a newer version of it. */
export async function reloadIfUpdated(
  current: string | null,
  reload: () => void = () => window.location.reload(),
): Promise<void> {
  try {
    const res = await fetch('/', { cache: 'no-store' });
    const latest = res.ok ? mainScript(await res.text()) : null;
    if (!current || !latest) return;
    const outdated = latest !== current;
    if (outdated && !busy()) reload();
    else usePageUpdateStore.setState({ ready: outdated });
  } catch {
    // The server is restarting; the next check will find it.
  }
}

/** Keep an open page on the newest version. */
export function watchForUpdates(): void {
  const current = mainScript(document.documentElement.outerHTML);
  if (!current) return;
  const check = () => {
    void reloadIfUpdated(current);
    // Asking also starts the updater again if it has stopped.
    fetchUpdateInfo()
      .then((info) => usePageUpdateStore.setState({ installing: info.state === 'updating' }))
      .catch(() => {});
  };
  check();
  window.setInterval(check, 30_000);
}
