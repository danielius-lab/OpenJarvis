import { describe, expect, it } from 'vitest';
import { isWakeLine } from './wake-line';

describe('isWakeLine', () => {
  it.each(["Wake up, daddy's home!", 'wake up daddys home', 'Hey Jarvis, wake up, that is home.'])(
    'knows %s', (line) => expect(isWakeLine(line)).toBe(true),
  );
  it.each(['Wake up.', 'How do I wake up my kids when we are at home?', "When is daddy's home game?"])(
    'leaves %s to the model', (line) => expect(isWakeLine(line)).toBe(false),
  );
});
