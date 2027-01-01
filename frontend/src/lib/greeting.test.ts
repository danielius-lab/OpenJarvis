import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const apiFetch = vi.hoisted(() => vi.fn());
vi.mock('./api', async (original) => ({ ...(await original<typeof import('./api')>()), apiFetch }));

const answer = (text: string) => new Response(JSON.stringify({ text }));

describe('the greeting', () => {
  beforeEach(() => {
    vi.resetModules();
    const saved = new Map<string, string>();
    vi.stubGlobal('localStorage', {
      getItem: (key: string) => saved.get(key) ?? null,
      setItem: (key: string, value: string) => void saved.set(key, value),
      removeItem: (key: string) => void saved.delete(key),
    });
    apiFetch.mockReset();
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it('asks again the next day, but not after he greeted today', async () => {
    vi.useFakeTimers({ now: new Date(2027, 0, 1, 8), toFake: ['Date'] });
    const { fetchGreeting } = await import('./greeting');
    apiFetch.mockResolvedValueOnce(answer(''));
    expect(await fetchGreeting()).toBe('');
    expect(await fetchGreeting()).toBe('');
    expect(apiFetch).toHaveBeenCalledTimes(1);
    vi.setSystemTime(new Date(2027, 0, 2, 8));
    apiFetch.mockResolvedValueOnce(answer('Good morning, Daniel.'));
    expect(await fetchGreeting()).toBe('Good morning, Daniel.');
  });

  it('falls back to the usual reply when it fails, and tries again later', async () => {
    const { fetchGreeting } = await import('./greeting');
    apiFetch.mockRejectedValueOnce(new Error('offline'));
    expect(await fetchGreeting()).toBe('');
    apiFetch.mockResolvedValueOnce(answer('Good morning.'));
    expect(await fetchGreeting()).toBe('Good morning.');
  });

  it('counts only once he is heard, and joins the conversation', async () => {
    const { onceHeard } = await import('./greeting');
    const { useTtsStore } = await import('./tts');
    const { useAppStore } = await import('./store');
    apiFetch.mockResolvedValue(answer(''));
    useTtsStore.setState({ state: 'loading', speakingId: 'clap' });
    onceHeard('Good morning.');
    useTtsStore.setState({ state: 'idle', speakingId: null });
    expect(apiFetch).not.toHaveBeenCalled();
    useTtsStore.setState({ state: 'loading', speakingId: 'clap' });
    onceHeard('Good morning.');
    useTtsStore.setState({ state: 'speaking' });
    expect(apiFetch.mock.calls[0][0]).toBe('/v1/greeting/said');
    expect(useAppStore.getState().messages.map((m) => m.content)).toEqual(['Good morning.']);
  });
});
