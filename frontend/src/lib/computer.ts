import { create } from 'zustand';
import { apiFetch } from './api';

/** The clap helper listens here, only for this page; it knows the same number. */
export const HELPER_ADDRESS = 'http://127.0.0.1:47615/';

/**
 * waiting: the browser may be asking whether this page may reach the helper.
 * off: turned off in the helper's window. missing: no helper answers.
 */
export type ComputerState = 'missing' | 'waiting' | 'blocked' | 'off' | 'ready';

export const useComputerStore = create<{ state: ComputerState }>(() => ({ state: 'missing' }));

export const computerReady = () => useComputerStore.getState().state === 'ready';

const LOOK_AGAIN_MS = 30_000;
/** Windows itself takes about two seconds to say that no helper is there. */
const SILENT_MS = 4000;

/** What the user told the browser about reaching the helper. */
async function permission(): Promise<PermissionState | null> {
  for (const name of ['loopback-network', 'local-network-access']) {
    try {
      const answer = await navigator.permissions.query({ name: name as PermissionName });
      return answer.state;
    } catch {
      // This browser does not know that name.
    }
  }
  return null;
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
    const { ready } = (await answer.json()) as { ready: boolean };
    asked = false;
    set(ready ? 'ready' : 'off');
  } catch {
    const allowed = await permission();
    // A question that was closed without an answer can be asked again.
    asked = asked && allowed === 'prompt';
    set(allowed === 'denied' ? 'blocked' : asked ? 'waiting' : 'missing');
  } finally {
    clearTimeout(slow);
  }
}

/** Look again, unless that would only repeat the browser's question. */
export function lookAgain(): void {
  if (!asked) void findComputer();
}

/** Keep knowing whether the helper is there; gives a way to stop. */
export function watchComputer(): () => void {
  void findComputer();
  const timer = setInterval(lookAgain, LOOK_AGAIN_MS);
  return () => clearInterval(timer);
}

let last: Promise<void> = Promise.resolve();

/** Pass one request of Jarvis on to the helper, after the ones before it. */
export function doOnComputer(data: string): Promise<void> {
  last = last.then(async () => {
    const { id, action, value } = JSON.parse(data) as { id: string; action: string; value: string };
    let result = { ok: false, text: 'The clap helper on this computer did not answer.' };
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
      body: JSON.stringify({ id, ok: result.ok, text: result.text.slice(0, 500) }),
    });
  }).catch(() => {}); // Jarvis stops waiting by himself and says so.
  return last;
}
