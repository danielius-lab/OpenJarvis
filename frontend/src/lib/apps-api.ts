import { apiFetch } from './api';

export type AppId = 'google' | 'gmail' | 'github' | 'weather';

export interface AppStatus {
  id: AppId;
  connected: boolean;
  /** Google only: the one-time setup is done, so signing in is possible. */
  ready?: boolean;
  /** Google only: the address Google has to send the sign-in back to. */
  redirect_uri?: string;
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

/** Read from the app once. Returns what is wrong, or null when it works. */
export async function tryApp(id: AppId): Promise<string | null> {
  const result = await read(await apiFetch(`/v1/apps/${id}/test`, { method: 'POST' }));
  return result.works ? null : result.problem;
}

export async function googleSignInUrl(): Promise<string> {
  return (await read(await apiFetch(`/v1/apps/google/start?origin=${origin()}`))).url;
}
