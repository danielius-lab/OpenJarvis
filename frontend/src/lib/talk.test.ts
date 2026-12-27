import { describe, expect, it } from 'vitest';
import { createPauseDetector } from './talk';

describe('createPauseDetector', () => {
  it('finishes after a pause that follows speech, not during short gaps', () => {
    const check = createPauseDetector(0);
    expect(check(0.5, 1000)).toBeNull();
    expect(check(0, 1200)).toBeNull();
    expect(check(0.5, 1250)).toBeNull();
    expect(check(0, 1500)).toBe('quiet');
    expect(check(0, 1850)).toBeNull();
    expect(check(0, 1900)).toBe('done');
  });
  it('takes the early words back when more is said, however softly', () => {
    const check = createPauseDetector(0);
    check(0.5, 1000);
    expect(check(0, 1250)).toBe('quiet');
    expect(check(0.08, 1300)).toBe('resumed');
    expect(check(0.08, 1350)).toBeNull();
    check(0.5, 1400);
    expect(check(0, 1650)).toBe('quiet');
    expect(check(0.5, 1700)).toBe('resumed');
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
