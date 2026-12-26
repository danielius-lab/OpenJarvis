import { describe, expect, it } from 'vitest';
import { createPauseDetector } from './talk';

describe('createPauseDetector', () => {
  it('finishes after a pause that follows speech, not during short gaps', () => {
    const check = createPauseDetector(0);
    expect(check(0.5, 1000)).toBeNull();
    expect(check(0, 2000)).toBeNull();
    expect(check(0.5, 2200)).toBeNull();
    expect(check(0, 3600)).toBeNull();
    expect(check(0, 3700)).toBe('done');
  });
  it('gives up when nothing was said', () => {
    const check = createPauseDetector(0);
    expect(check(0.02, 7900)).toBeNull();
    expect(check(0.02, 8000)).toBe('silent');
  });
  it('stops at the time limit even if the noise never ends', () => {
    const check = createPauseDetector(0);
    expect(check(0.5, 59900)).toBeNull();
    expect(check(0.5, 60000)).toBe('done');
  });
});
