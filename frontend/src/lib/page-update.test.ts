import { afterEach, describe, expect, it, vi } from 'vitest';

// The store reads saved settings while it loads.
vi.stubGlobal('localStorage', { getItem: () => null, setItem: () => {}, removeItem: () => {} });
const { mainScript, reloadIfUpdated, usePageUpdateStore } = await import('./page-update');
const { useTalkStore } = await import('./talk');

const page = (hash: string) => `<script type="module" src="/assets/index-${hash}.js"></script>`;

function serve(html: string, ok = true) {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok, text: async () => html }));
  vi.stubGlobal('document', { querySelectorAll: () => [], activeElement: null });
}

afterEach(() => {
  vi.unstubAllGlobals();
  useTalkStore.setState({ live: false });
});

describe('page updates', () => {
  const old = mainScript(page('old-1'));

  it('reloads once the server has a newer page', async () => {
    serve(page('new_2'));
    const reload = vi.fn();
    await reloadIfUpdated(old, reload);
    expect(reload).toHaveBeenCalledOnce();
  });

  it('stays when nothing changed or the server answers with an error', async () => {
    const reload = vi.fn();
    serve(page('old-1'));
    await reloadIfUpdated(old, reload);
    serve(page('new_2'), false);
    await reloadIfUpdated(old, reload);
    expect(reload).not.toHaveBeenCalled();
  });

  it('says so instead of interrupting a conversation', async () => {
    serve(page('new_2'));
    useTalkStore.setState({ live: true });
    const reload = vi.fn();
    await reloadIfUpdated(old, reload);
    expect(reload).not.toHaveBeenCalled();
    expect(usePageUpdateStore.getState().ready).toBe(true);
  });
});
