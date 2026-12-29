import { describe, expect, it } from 'vitest';
import { codespacePage, isOff } from './power';

describe('codespacePage', () => {
  it('finds the page that starts him', () => {
    expect(codespacePage('my-space-abc1-8000.app.github.dev')).toBe('https://my-space-abc1.github.dev');
  });

  it('is only for codespaces', () => {
    expect(codespacePage('localhost')).toBeNull();
    expect(codespacePage('x-8000.app.github.dev.evil.com')).toBeNull();
  });
});

describe('isOff', () => {
  it('waits out the short silence of an update', () => {
    expect(isOff(null, 1e6)).toBe(false);
    expect(isOff(1e6, 1e6 + 60_000)).toBe(false);
    expect(isOff(1e6, 1e6 + 90_000)).toBe(true);
  });
});
