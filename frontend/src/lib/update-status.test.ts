import { describe, expect, it } from 'vitest';
import { describeState } from './update-status';

describe('describeState', () => {
  it('says plainly whether Jarvis is up to date', () => {
    expect(describeState('newest').text).toBe('Up to date');
    expect(describeState('updating').text).toBe('Updating…');
  });

  it('says what to do when Jarvis is asleep', () => {
    expect(describeState('offline').help).toContain('github.com/codespaces');
    expect(describeState(undefined).text).toBe('Unknown');
  });
});
