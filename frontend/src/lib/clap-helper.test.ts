import { describe, expect, it } from 'vitest';
import { clapHelper } from './clap-helper';

describe('clapHelper', () => {
  it('opens the Jarvis it was downloaded from', () => {
    const file = clapHelper('https://my-space-8000.app.github.dev');
    expect(file).toContain('JARVIS_URL = "https://my-space-8000.app.github.dev"');
    expect(file).not.toContain('__JARVIS_URL__');
  });

  it('refuses an address that could smuggle in a command', () => {
    expect(() => clapHelper('https://x.dev"; import os #')).toThrow();
  });
});
