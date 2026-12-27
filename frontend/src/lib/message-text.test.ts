import { describe, expect, it } from 'vitest';
import { toSpeakableText } from './message-text';

describe('toSpeakableText', () => {
  it('removes emphasis markers so they are not read aloud', () => {
    expect(toSpeakableText('This is **very important** and *useful*.')).toBe(
      'This is very important and useful.',
    );
  });

  it('drops headings, bullets and numbering and pauses between lines', () => {
    const out = toSpeakableText('## Steps\n- first\n- second\n1. third');
    expect(out).toBe('Steps. first. second. third.');
  });

  it('keeps link text, drops URLs and inline code ticks', () => {
    expect(toSpeakableText('See [the docs](https://x.dev/a) and run `ls` now. https://x.dev')).toBe(
      'See the docs and run ls now.',
    );
  });

  it('replaces code blocks and removes emoji and think tags', () => {
    const out = toSpeakableText('<think>hmm</think>Done 😀\n```py\nprint(1)\n```');
    expect(out).toContain('code block omitted');
    expect(out).not.toMatch(/print|😀|think|hmm/);
  });

  it('keeps snake_case words intact', () => {
    expect(toSpeakableText('use file_read now')).toBe('use file_read now');
  });
});

describe('units and symbols', () => {
  it.each([
    ["It is 12°C in Vilnius.", 'It is 12 degrees Celsius in Vilnius.'],
    ['It is -4 °C and 1°C later.', 'It is minus 4 degrees Celsius and 1 degree Celsius later.'],
    ['Between 5 C and 8 C.', 'Between 5 degrees Celsius and 8 degrees Celsius.'],
    ['Expect 10–15°C, or 3-7°C at night.', 'Expect 10 to 15 degrees Celsius, or 3 to 7 degrees Celsius at night.'],
    ['Wind 20 km/h, 60% rain.', 'Wind 20 kilometers per hour, 60 percent rain.'],
    ['It costs €5.50 or $3 million.', 'It costs 5.50 euros or 3 million dollars.'],
    ['It is 72°F.', 'It is 72 degrees Fahrenheit.'],
    ['Turn 90° left.', 'Turn 90 degrees left.'],
    ['Call 555-1234 at 10:30.', 'Call 555-1234 at 10:30.'],
    ['Vitamin C and 3 cats.', 'Vitamin C and 3 cats.'],
    ['Temperatures from −3°C.', 'Temperatures from minus 3 degrees Celsius.'],
    ['Shown in °C.', 'Shown in degrees Celsius.'],
  ])('%s', (written, spoken) => {
    expect(toSpeakableText(written)).toBe(spoken);
  });
});
