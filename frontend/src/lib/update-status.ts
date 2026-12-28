import { apiFetch } from './api';

export interface UpdateInfo {
  /** Null when this Jarvis does not update himself. */
  version: string | null;
  date?: string;
  pull_request?: number | null;
  state?: 'newest' | 'updating' | 'failed' | 'stalled' | 'unknown';
}

export async function fetchUpdateInfo(): Promise<UpdateInfo> {
  const res = await apiFetch('/v1/update');
  if (!res.ok) throw new Error(`error ${res.status}`);
  return res.json();
}

/** The state in plain words, with the color that goes with it. */
export function describeState(state: UpdateInfo['state']): { text: string; help: string; color: string } {
  switch (state) {
    case 'newest':
      return { text: 'Up to date', help: 'Merged changes arrive here by themselves.', color: 'var(--color-success)' };
    case 'updating':
      return {
        text: 'Updating…',
        help: 'A newer version is being installed. This takes a few minutes.',
        color: 'var(--color-accent)',
      };
    case 'failed':
      return {
        text: 'Update failed',
        help: 'Jarvis tries again within 10 minutes.',
        color: 'var(--color-error)',
      };
    case 'stalled':
      return {
        text: 'Not checking',
        help: 'Jarvis stopped looking for updates. Stop the codespace and open it again.',
        color: 'var(--color-error)',
      };
    default:
      return { text: 'Unknown', help: 'Jarvis could not check for updates.', color: 'var(--color-text-tertiary)' };
  }
}
