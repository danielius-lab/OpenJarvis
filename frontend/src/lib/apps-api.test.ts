import { describe, expect, it } from 'vitest';
import { claudeLine, type ClaudeStatus } from './apps-api';

const status: ClaudeStatus = {
  installed: true, signed_in: true, account: 'me@example.com', used_today: 4, daily_limit: 30, steps_today: 12, daily_steps: 120, week_percent: 23, week_limit: 70, limit: '', paused: false,
};

describe('claudeLine', () => {
  it('shows what was used', () => {
    expect(claudeLine(status)).toBe('4 of 30 questions and 12 of 120 clicking steps today. Your week is 23% used.');
  });
  it('says when the week is not known', () => {
    expect(claudeLine({ ...status, week_percent: null })).toContain('not said yet');
  });
  it('says why he stopped', () => {
    expect(claudeLine({ ...status, limit: 'day', used_today: 30 })).toContain('until tomorrow');
    expect(claudeLine({ ...status, limit: 'week', week_percent: 71 })).toContain('stops at 70%');
    expect(claudeLine({ ...status, paused: true })).toContain('few minutes');
  });
});
