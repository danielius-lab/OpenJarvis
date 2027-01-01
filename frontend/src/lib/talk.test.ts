import { describe, expect, it } from 'vitest';
import { createPauseDetector } from './talk';

describe('createPauseDetector', () => {
  it('waits two and a half seconds after the last word', () => {
    const check = createPauseDetector(0);
    expect(check(0.5, 1000)).toBeNull();
    expect(check(0, 2150)).toBeNull();
    expect(check(0, 2200)).toBe('quiet');
    expect(check(0, 3450)).toBeNull();
    expect(check(0, 3500)).toBe('done');
  });
  it('lets someone stop to think and then go on', () => {
    const check = createPauseDetector(0);
    check(0.5, 1000);
    expect(check(0, 2200)).toBe('quiet');
    expect(check(0, 3000)).toBeNull();
    expect(check(0.5, 3100)).toBe('resumed');
    expect(check(0, 4300)).toBe('quiet');
    expect(check(0, 5550)).toBeNull();
    expect(check(0, 5600)).toBe('done');
  });
  it('gets the words ready again after a soft sound, without waiting longer', () => {
    const check = createPauseDetector(0);
    check(0.5, 1000);
    expect(check(0, 2200)).toBe('quiet');
    expect(check(0.08, 2210)).toBe('resumed');
    expect(check(0.08, 2220)).toBeNull();
    expect(check(0, 3420)).toBe('quiet');
    expect(check(0, 3500)).toBe('done');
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
