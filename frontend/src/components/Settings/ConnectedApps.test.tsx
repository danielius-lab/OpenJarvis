import { renderToStaticMarkup } from 'react-dom/server';
import { afterEach, describe, expect, it, vi } from 'vitest';

afterEach(() => vi.unstubAllGlobals());

async function titles(desktop: boolean) {
  vi.resetModules();
  vi.stubGlobal('localStorage', { getItem: () => null });
  vi.stubGlobal('window', desktop ? { __TAURI_INTERNALS__: {} } : {});
  const { SettingsPage } = await import('../../pages/SettingsPage');
  const html = renderToStaticMarkup(<SettingsPage />);
  return [...html.matchAll(/<h3[^>]*>([^<]*)<\/h3>/g)].map((m) => m[1]);
}

describe('Settings sections', () => {
  it('shows only what works on the web', async () => {
    expect(await titles(false)).toEqual([
      'Appearance', 'Connected apps', 'Reminders', 'Claude for hard questions and clicking', 'Computer control', 'Clap to open', 'API keys', 'Speech', 'Data', 'Connection', 'Answers', 'About',
    ]);
  });

  it('keeps the desktop-only sections in the desktop app', async () => {
    const shown = await titles(true);
    expect(shown).toEqual(expect.arrayContaining(['Inference source', 'Models', 'API Keys', 'Updates']));
    expect(shown).not.toContain('Connected apps');
  });
});
