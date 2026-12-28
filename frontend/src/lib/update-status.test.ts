import { describe, expect, it } from 'vitest';
import { describeState } from './update-status';

describe('describeState', () => {
  it('says plainly whether Jarvis is up to date', () => {
    expect(describeState('newest').text).toBe('Up to date');
    expect(describeState('updating').text).toBe('Updating…');
  });

  it('says what to do when updates have stopped', () => {
    expect(describeState('stalled').help).toContain('Stop the codespace');
    expect(describeState(undefined).text).toBe('Unknown');
  });
});
