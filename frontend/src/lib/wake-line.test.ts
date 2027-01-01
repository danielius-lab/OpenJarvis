import { describe, expect, it } from 'vitest';
import { isForJarvis, isHush, isJustCalled, isWakeLine } from './wake-line';

describe('isWakeLine', () => {
  it.each(["Wake up, daddy's home!", 'wake up daddys home', 'Hey Jarvis, wake up, that is home.'])(
    'knows %s', (line) => expect(isWakeLine(line)).toBe(true),
  );
  it.each(['Wake up.', 'How do I wake up my kids when we are at home?', "When is daddy's home game?"])(
    'leaves %s to the model', (line) => expect(isWakeLine(line)).toBe(false),
  );
});

describe('isForJarvis', () => {
  it.each(['Jarvis, what time is it?', "What's the weather, jarvis?", 'Hey Jervis.', "Wake up, daddy's home!"])(
    'answers %s', (line) => expect(isForJarvis(line)).toBe(true),
  );
  it.each(['Thank you.', 'What time is it?', 'I use Java at work.', 'Travis is here.', ''])(
    'ignores "%s"', (line) => expect(isForJarvis(line)).toBe(false),
  );
});

describe('isJustCalled', () => {
  it('tells a call from a question', () => {
    expect(isJustCalled('Hey, Jarvis!')).toBe(true);
    expect(isJustCalled('Jarvis, what time is it?')).toBe(false);
  });
});

describe('isHush', () => {
  it.each(['Jarvis, mute.', 'Hey Jarvis, stop listening please.', 'Jarvis, be quiet!'])(
    'obeys %s', (line) => expect(isHush(line)).toBe(true),
  );
  it.each(['Mute.', 'Jarvis, how do I mute Discord?', 'Jarvis, mute the music.'])(
    'answers or ignores %s', (line) => expect(isHush(line)).toBe(false),
  );
});
