import { describe, expect, it } from 'vitest';
import { createPauseDetector } from './talk';

describe('createPauseDetector', () => {
  it('finishes after a pause that follows speech, not during short gaps', () => {
    const check = createPauseDetector(0);
    expect(check(0.5, 1000)).toBeNull();
    expect(check(0, 1700)).toBeNull();
    expect(check(0.5, 1750)).toBeNull();
    expect(check(0, 2500)).toBeNull();
    expect(check(0, 2550)).toBe('done');
  });
  it('gives up when nothing was said', () => {
    const check = createPauseDetector(0);
    expect(check(0.02, 29900)).toBeNull();
    expect(check(0.02, 30000)).toBe('silent');
  });
  it('stops at the time limit even if the noise never ends', () => {
    const check = createPauseDetector(0);
    expect(check(0.5, 44900)).toBeNull();
    expect(check(0.5, 45000)).toBe('done');
  });
});
