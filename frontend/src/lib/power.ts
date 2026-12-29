import { apiFetch } from './api';

export interface PowerInfo {
  /** Only a codespace can be turned off from here. */
  available: boolean;
  minutes: number;
  /** Whether GitHub let him turn off the last time; null if never tried. */
  allowed: boolean | null;
}

export const OFF_EVENT = 'jarvis-off';

/** An update makes him silent for a moment, so wait longer than that. */
const SILENT_MS = 90_000;

const TITLE = 'OpenJarvis';

export async function fetchPower(): Promise<PowerInfo> {
  const res = await apiFetch('/v1/power');
  if (!res.ok) throw new Error(`error ${res.status}`);
  return res.json();
}

/** Turn Jarvis off; false if GitHub did not allow it. */
export async function turnOff(): Promise<boolean> {
  try {
    const res = await apiFetch('/v1/power/off', { method: 'POST' });
    if (!res.ok) return false;
  } catch {
    // He can be gone before he answers.
  }
  window.dispatchEvent(new Event(OFF_EVENT));
  return true;
}

/** The page that starts the codespace this address belongs to. */
export function codespacePage(hostname: string): string | null {
  const name = hostname.match(/^([a-z0-9-]+)-\d+\.app\.github\.dev$/)?.[1];
  return name ? `https://${name}.github.dev` : null;
}

export const isOff = (silentSince: number | null, now: number): boolean =>
  silentSince !== null && now - silentSince >= SILENT_MS;

/** The clap helper finds an open Jarvis by this title, so change it when off. */
export function showOff(off: boolean): void {
  document.title = off ? 'Jarvis is off' : TITLE;
}
