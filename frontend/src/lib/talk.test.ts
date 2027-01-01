import { describe, expect, it } from 'vitest';
import { createPauseDetector } from './talk';

describe('createPauseDetector', () => {
  it('waits one and a half seconds after the last word', () => {
    const check = createPauseDetector(0);
    expect(check(0.5, 1000)).toBeNull();
    expect(check(0, 1650)).toBeNull();
    expect(check(0, 1700)).toBe('quiet');
    expect(check(0, 2450)).toBeNull();
    expect(check(0, 2500)).toBe('done');
  });
  it('lets someone stop to think and then go on', () => {
    const check = createPauseDetector(0);
    check(0.5, 1000);
    expect(check(0, 1700)).toBe('quiet');
    expect(check(0, 2300)).toBeNull();
    expect(check(0.5, 2400)).toBe('resumed');
    expect(check(0, 3100)).toBe('quiet');
    expect(check(0, 3850)).toBeNull();
    expect(check(0, 3900)).toBe('done');
  });
  it('gets the words ready again after a soft sound, without waiting longer', () => {
    const check = createPauseDetector(0);
    check(0.5, 1000);
    expect(check(0, 1700)).toBe('quiet');
    expect(check(0.08, 1710)).toBe('resumed');
    expect(check(0.08, 1720)).toBeNull();
    expect(check(0, 2420)).toBe('quiet');
    expect(check(0, 2500)).toBe('done');
  });
  it('gives up when nothing was said', () => {
    const check = createPauseDetector(0);
    expect(check(0.02, 29900)).toBeNull();
    expect(check(0.02, 30000)).toBe('silent');
  });
  it('gives up sooner when asked to', () => {
    const check = createPauseDetector(0, 8000);
    expect(check(0.02, 7900)).toBeNull();
    expect(check(0.02, 8000)).toBe('silent');
  });
  it('stops at the time limit even if the noise never ends', () => {
    const check = createPauseDetector(0);
    expect(check(0.5, 119900)).toBeNull();
    expect(check(0.5, 120000)).toBe('done');
  });
});
