import { describe, expect, it } from 'vitest';
import { getVoiceLevel, toEnvelope } from './voice-level';

describe('voice level', () => {
  it('measures loudness in 50 ms steps relative to the peak', () => {
    const samples = new Float32Array(300);
    samples.fill(0.25, 100, 200);
    samples.fill(0.5, 200);
    expect(toEnvelope(samples, 2000)).toEqual([0, 0.5, 1]);
  });
  it('handles silence', () => {
    expect(toEnvelope(new Float32Array(10), 100)).toEqual([0, 0]);
  });
  it('stays within range for voices that cannot be measured', () => {
    for (let t = 0; t < 3000; t += 16) {
      expect(getVoiceLevel(t)).toBeGreaterThanOrEqual(-0.06);
      expect(getVoiceLevel(t)).toBeLessThanOrEqual(1);
    }
  });
});
