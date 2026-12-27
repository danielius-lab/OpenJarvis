import { afterEach, describe, expect, it, vi } from 'vitest';

// The store reads saved settings while it loads.
vi.stubGlobal('localStorage', { getItem: () => null, setItem: () => {}, removeItem: () => {} });
const { liveUrl, openLiveWindow } = await import('./live-window');
const { useAppStore } = await import('./store');
const { useTalkStore } = await import('./talk');

afterEach(() => useTalkStore.setState({ live: false, toggle: null, interrupt: null }));

describe('live window', () => {
  it('keeps the chosen model, so a private choice stays private', () => {
    const open = vi.fn().mockReturnValue({ focus: vi.fn() });
    vi.stubGlobal('window', { open });
    useAppStore.setState({ selectedModel: 'qwen3.5:2b' });
    expect(openLiveWindow()).toBe(true);
    expect(open.mock.calls[0][0]).toBe('/live?model=qwen3.5%3A2b');
    expect(liveUrl('')).toBe('/live');
  });

  it('ends a conversation in this window first', () => {
    vi.stubGlobal('window', { open: () => null });
    const toggle = vi.fn();
    const interrupt = vi.fn();
    useTalkStore.setState({ live: true, toggle, interrupt });
    expect(openLiveWindow()).toBe(false);
    expect(toggle).toHaveBeenCalledOnce();
    expect(interrupt).toHaveBeenCalledOnce();
  });
});
