import { codespacePage } from './power';

/** Whether this browser runs on a phone or tablet; sw.js uses the same test. */
export const isPhone = (agent: string): boolean => /iPhone|iPad|Android/.test(agent);

/** Where the picture with this Jarvis's address comes from. */
export const codePicture = (origin: string): string =>
  `/v1/phone/code.svg?address=${encodeURIComponent(origin)}`;

/**
 * Lets a phone show a Start button when Jarvis is off (see public/sw.js).
 * Computers register it too if they still have an older one, which it removes.
 */
export async function prepareForOff(): Promise<void> {
  const params = new URLSearchParams(window.location.search);
  if (params.has('now')) {
    // Otherwise reloading while he is off would show GitHub's error page.
    window.history.replaceState(window.history.state, '', window.location.pathname);
  }
  if (!('serviceWorker' in navigator)) return;
  try {
    const old = await navigator.serviceWorker.getRegistration();
    const wanted = isPhone(navigator.userAgent) && codespacePage(window.location.hostname);
    if (wanted || old) await navigator.serviceWorker.register('/sw.js');
  } catch {
    // Jarvis works without it.
  }
}
