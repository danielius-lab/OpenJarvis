import { apiFetch } from './api';

export type AppId = 'google' | 'calendar' | 'gmail' | 'github' | 'garmin' | 'weather';

export interface AppStatus {
  id: AppId;
  connected: boolean;
  /** Google only: the one-time setup is done, so signing in is possible. */
  ready?: boolean;
}

export interface AppsStatus {
  apps: AppStatus[];
  groq: boolean;
}

async function read(res: Response) {
  const data = await res.json().catch(() => null);
  if (!res.ok || !data) {
    throw new Error(
      typeof data?.detail === 'string' ? data.detail : `Jarvis did not answer (error ${res.status}).`,
    );
  }
  return data;
}

const origin = () => encodeURIComponent(window.location.origin);

export async function fetchApps(): Promise<AppsStatus> {
  return read(await apiFetch(`/v1/apps?origin=${origin()}`));
}

export async function connectApp(id: AppId, values: Record<string, string>): Promise<void> {
  await read(
    await apiFetch(`/v1/apps/${id}/connect`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(values),
    }),
  );
}

export async function disconnectApp(id: AppId): Promise<void> {
  await read(await apiFetch(`/v1/apps/${id}`, { method: 'DELETE' }));
}

/** Read from the app once: what is wrong, or what was seen when it works. */
export async function tryApp(id: AppId): Promise<{ problem?: string; seen?: string }> {
  const result = await read(await apiFetch(`/v1/apps/${id}/test`, { method: 'POST' }));
  return result.works ? { seen: result.seen } : { problem: result.problem };
}

export async function googleSignInUrl(): Promise<string> {
  return (await read(await apiFetch(`/v1/apps/google/start?origin=${origin()}`))).url;
}

export interface ClaudeStatus {
  installed: boolean;
  signed_in: boolean;
  /** The e-mail address of the Claude account, when known. */
  account: string;
  used_today: number;
  daily_limit: number;
  /** Clicks and other steps on the screen. */
  steps_today: number;
  daily_steps: number;
  /** How full the whole week is, by anyone's use. Null until Claude says so. */
  week_percent: number | null;
  week_limit: number;
  limit: '' | 'day' | 'week' | 'session' | 'plan';
  paused: boolean;
}

export async function fetchClaude(): Promise<ClaudeStatus> {
  return read(await apiFetch('/v1/apps/claude'));
}

/** Sign Jarvis out of Claude, so that another account can sign in. */
export async function signOutOfClaude(): Promise<void> {
  await read(await apiFetch('/v1/apps/claude', { method: 'DELETE' }));
}

/** What Jarvis does with the Claude plan right now, in plain words. */
export function claudeLine(status: ClaudeStatus): string {
  const used = `${status.used_today} of ${status.daily_limit} questions and ${status.steps_today} of ${status.daily_steps} clicking steps today.`;
  const week = status.week_percent === null ? ' Claude has not said yet how full your week is.' : ` Your week is ${status.week_percent}% used.`;
  const why = {
    day: ' That is all the questions for today, so he uses the free brain for them until tomorrow.',
    week: ` He stops at ${status.week_limit}% and leaves the rest to you.`,
    session: ' You used Claude a lot in the last hours, so he uses the free brain for now.',
    plan: ' Your Claude limit is reached, so he uses the free brain for now.',
    '': status.paused ? ' Claude did not answer last time, so he uses the free brain for a few minutes.' : '',
  }[status.limit];
  return used + week + why;
}
