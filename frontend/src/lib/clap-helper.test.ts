import { describe, expect, it } from 'vitest';
import { clapInstaller } from './clap-helper';

const file = clapInstaller('https://my-space-8000.app.github.dev');

describe('clapInstaller', () => {
  it('opens the Jarvis it was downloaded from', () => {
    expect(file).toContain('"https://my-space-8000.app.github.dev"');
    expect(file).not.toContain('__JARVIS_URL__');
  });

  it('is a file Windows can both run and compile', () => {
    expect(file.startsWith('// 2>nul||@goto :install\r\n/*\r\n:install\r\n')).toBe(true);
    expect(file.replace(/\r\n/g, '')).not.toMatch(/[\r\n]/);
    expect(file).not.toMatch(/[^\x00-\x7f]/);
    // The comment around the script must end only where the program begins.
    expect(file.indexOf('*/')).toBe(file.indexOf('exit /b 1\r\n*/') + 'exit /b 1\r\n'.length);
  });

  it('refuses an address that could smuggle in a command', () => {
    expect(() => clapInstaller('https://x.dev" & calc & "')).toThrow();
  });
});
