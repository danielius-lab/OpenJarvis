import { apiFetch } from './api';

export interface Reminder {
  id: string;
  text: string;
  /** Seconds since 1970. */
  at: number;
  /** Whether it will arrive even when Jarvis is off. */
  sent: boolean;
}

export interface RemindersInfo {
  /** Whether the phone is connected. */
  on: boolean;
  /** The topic to follow in the ntfy app. */
  code: string;
  reminders: Reminder[];
}

async function ask(path: string, method: string, problem: string, body?: unknown): Promise<Response> {
  const res = await apiFetch(`/v1/reminders${path}`, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (res.ok) return res;
  const detail = res.status === 409 ? (await res.json().catch(() => null))?.detail : null;
  throw new Error(detail || problem);
}

export const fetchReminders = async (): Promise<RemindersInfo> =>
  (await ask('', 'GET', 'The reminders could not be read.')).json();

/** Sends a test message to the phone. */
export const connectPhone = (): Promise<unknown> =>
  ask('/connect', 'POST', 'The phone service did not answer. Try again in a minute.');

export const disconnectPhone = (): Promise<unknown> =>
  ask('', 'DELETE', 'The phone service did not answer, so some reminders may still come. Try again in a minute.');

export async function cancelReminder(id: string): Promise<void> {
  const { gone } = await (await ask(`/${id}`, 'DELETE', 'It could not be cancelled.')).json();
  if (!gone) throw new Error('The phone service did not answer, so this one may still come. Jarvis keeps trying.');
}

export async function addReminder(text: string, at: Date): Promise<void> {
  try {
    await ask('', 'POST', 'He could not set the reminder.', { text, at: at.getTime() / 1000 });
  } catch (e) {
    throw new Error(`The task is saved, but without a reminder. ${(e as Error).message}`);
  }
}

/** A finished task needs no reminder any more. */
export async function cancelRemindersFor(text: string): Promise<void> {
  try {
    const { reminders } = await fetchReminders();
    const same = reminders.filter((r) => r.text.toLowerCase() === text.slice(0, 100).toLowerCase());
    for (const r of same) await cancelReminder(r.id);
  } catch {
    // It is still listed in Settings, so it can be cancelled there.
  }
}

/** `now` the way a datetime-local field wants it. */
export function soonest(now: Date): string {
  const local = new Date(now.getTime() - now.getTimezoneOffset() * 60_000);
  return local.toISOString().slice(0, 16);
}

export function whenLabel(at: number, now: Date): string {
  const date = new Date(at * 1000);
  const time = date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  const days = Math.round((new Date(date).setHours(0, 0, 0, 0) - new Date(now).setHours(0, 0, 0, 0)) / 86_400_000);
  if (days === 0) return `Today, ${time}`;
  if (days === 1) return `Tomorrow, ${time}`;
  return `${date.toLocaleDateString([], { weekday: 'short', day: 'numeric', month: 'short' })}, ${time}`;
}
