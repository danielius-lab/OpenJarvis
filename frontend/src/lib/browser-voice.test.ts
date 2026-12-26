import { describe, expect, it } from 'vitest';
import { pickVoice, splitForSpeech } from './browser-voice';

const v = (name: string, lang: string, localService = true) => ({ name, lang, localService });

describe('pickVoice', () => {
  const david = v('Microsoft David - English (United States)', 'en-US');
  const zira = v('Microsoft Zira - English (United States)', 'en-US');
  const george = v('Microsoft George - English (United Kingdom)', 'en-GB');
  const online = v('Google UK English Male', 'en-GB', false);
  const german = v('Microsoft Stefan - German', 'de-DE');

  it('defaults to a British male voice', () => {
    expect(pickVoice([german, zira, david, george], '')).toBe(george);
  });
  it('keeps replies on the device unless an online voice is chosen', () => {
    expect(pickVoice([online, zira, david], '')).toBe(david);
    expect(pickVoice([online, zira, david], online.name)).toBe(online);
    expect(pickVoice([online], '')).toBe(online);
  });
  it('does not mistake "Female" for a male voice', () => {
    const female = v('UK English Female', 'en-US');
    expect(pickVoice([female, david], '')).toBe(david);
  });
  it('falls back when the saved voice is gone, and handles no voices', () => {
    expect(pickVoice([david], 'Missing')).toBe(david);
    expect(pickVoice([], '')).toBeUndefined();
  });
});

describe('splitForSpeech', () => {
  it('keeps short text whole', () => {
    expect(splitForSpeech('Hello there. How are you?')).toEqual(['Hello there. How are you?']);
  });
  it('splits long text without losing words', () => {
    const text = `${'word '.repeat(120)}end. ${'Short one. '.repeat(40)}`;
    const chunks = splitForSpeech(text);
    expect(chunks.every((c) => c.length > 0 && c.length <= 200)).toBe(true);
    expect(chunks.join(' ').split(/\s+/)).toEqual(text.trim().split(/\s+/));
  });
});
