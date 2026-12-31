import { describe, expect, it } from 'vitest';
import { describeState, downloadProblem } from './update-status';

describe('downloadProblem', () => {
  it('holds a download back only while a newer version may be coming', () => {
    expect(downloadProblem({ version: 'a', state: 'updating' })).toContain('Wait');
    expect(downloadProblem({ version: 'a', state: 'stalled' })).toContain('Wait');
    expect(downloadProblem({ version: 'a', state: 'newest' })).toBeNull();
    expect(downloadProblem({ version: null })).toBeNull();
  });
});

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
