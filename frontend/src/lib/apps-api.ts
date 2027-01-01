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
