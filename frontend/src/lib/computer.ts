import { create } from 'zustand';
import { apiFetch } from './api';

/** The clap helper listens here, only for this page; it knows the same number. */
export const HELPER_ADDRESS = 'http://127.0.0.1:47615/';

/**
 * waiting: the browser may be asking whether this page may reach the helper.
 * off: turned off in the helper's window. missing: no helper answers.
 */
export type ComputerState = 'missing' | 'waiting' | 'blocked' | 'off' | 'ready';

export const useComputerStore = create<{
  state: ComputerState;
  /** Which helper it is; the first ones did not say. */
  version: number;
}>(() => ({ state: 'missing', version: 0 }));

/** The helper that Settings offers now: VERSION in jarvis-clap.pyw. */
export const NEWEST_HELPER = 5;
/** The first helper that can replace itself, after a yes on the computer. */
export const UPDATING_HELPER = 5;
/** The first helper that sees the screen and clicks. */
export const SEEING_HELPER = 2;

export const computerReady = () => useComputerStore.getState().state === 'ready';

const LOOK_AGAIN_MS = 30_000;
const SILENT_MS = 1500;

/** Whether the user told the browser that this page may not reach the helper. */
async function isBlocked(): Promise<boolean> {
  for (const name of ['loopback-network', 'local-network-access']) {
    try {
      const answer = await navigator.permissions.query({ name: name as PermissionName });
      return answer.state === 'denied';
    } catch {
      // This browser does not know that name.
    }
  }
  return false;
}

/** The browser asked, and nothing came of it: do not make it ask again and again. */
let asked = false;
let looking: Promise<void> | null = null;

/** Look whether the helper is there. The browser asks the user the first time. */
export function findComputer(): Promise<void> {
  looking ??= look().finally(() => {
    looking = null;
  });
  return looking;
}

async function look(): Promise<void> {
  const set = (state: ComputerState) => useComputerStore.setState({ state });
  // Only Windows has a helper; elsewhere there is nobody to look for.
  if (!/Windows/.test(navigator.userAgent)) return;
  // The request hangs for as long as the browser's question is open.
  const slow = setTimeout(() => {
    asked = true;
    set('waiting');
  }, SILENT_MS);
  try {
    const answer = await fetch(HELPER_ADDRESS);
    const { ready, sees, version } = (await answer.json()) as {
      ready: boolean;
      sees?: boolean;
      version?: number;
    };
    asked = false;
    useComputerStore.setState({ version: version ?? (sees ? SEEING_HELPER : 1) });
    set(ready ? 'ready' : 'off');
  } catch {
    set((await isBlocked()) ? 'blocked' : 'missing');
  } finally {
    clearTimeout(slow);
  }
}

/** Send the running helper a newer one. He asks on the computer before he takes it. */
export async function updateHelper(source: string): Promise<string | null> {
  try {
    const answer = await fetch(`${HELPER_ADDRESS}update`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ source }),
    });
    const { ok, text } = (await answer.json()) as HelperResult;
    return ok ? null : text;
  } catch {
    return 'The clap helper did not answer. Download it below instead.';
  }
}

/** Keep knowing whether the helper is there; gives a way to stop. */
export function watchComputer(): () => void {
  void findComputer();
  const timer = setInterval(() => {
    if (!asked) void findComputer();
  }, LOOK_AGAIN_MS);
  // Somebody who opened a new helper comes back to see whether it worked.
  const back = () => void (asked || findComputer());
  window.addEventListener('focus', back);
  return () => {
    clearInterval(timer);
    window.removeEventListener('focus', back);
  };
}

const PHASES: Record<string, string> = {
  look: 'Looking at your screen...',
  read_controls: 'Reading the window...',
  click: 'Clicking...',
  type_in: 'Typing...',
  scroll: 'Scrolling...',
};

/** What to show while one request of Jarvis is done. */
export function phaseFor(data: string): string {
  const { action } = JSON.parse(data) as { action: string };
  return PHASES[action] ?? 'Working on your computer...';
}

interface HelperResult {
  ok: boolean;
  text: string;
  picture?: string;
  screen?: unknown;
  stop?: boolean;
}

let last: Promise<void> = Promise.resolve();

/** Pass one request of Jarvis on to the helper, after the ones before it. */
export function doOnComputer(data: string): Promise<void> {
  last = last.then(async () => {
    const { id, action, value } = JSON.parse(data) as { id: string; action: string; value: string };
    let result: HelperResult = { ok: false, text: 'The clap helper on this computer did not answer.' };
    try {
      const answer = await fetch(HELPER_ADDRESS, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action, value }),
      });
      if (answer.ok) result = await answer.json();
    } catch {
      void findComputer();
    }
    await apiFetch('/v1/computer/result', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...result, id, text: result.text.slice(0, 500) }),
    });
  }).catch(() => {}); // Jarvis stops waiting by himself and says so.
  return last;
}
