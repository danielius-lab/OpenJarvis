import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { PieceRecorder } from './pieces';

/** Gives the sound it was "told" since it started, like a real recorder. */
class FakeRecorder extends EventTarget {
  static all: FakeRecorder[] = [];
  state = 'inactive';
  mimeType = 'audio/webm';
  ondataavailable: ((e: { data: Blob }) => void) | null = null;
  onstop: (() => void) | null = null;
  private unsent = '';
  constructor() {
    super();
    FakeRecorder.all.push(this);
  }
  start() { this.state = 'recording'; }
  say(text: string) { if (this.state === 'recording') this.unsent += text; }
  requestData() {
    this.ondataavailable?.({ data: new Blob([this.unsent]) });
    this.unsent = '';
    this.dispatchEvent(new Event('dataavailable'));
  }
  stop() {
    this.state = 'inactive';
    this.ondataavailable?.({ data: new Blob([this.unsent]) });
    queueMicrotask(() => this.onstop?.());
  }
}

const say = (text: string) => FakeRecorder.all.forEach((r) => r.say(text));
const settle = () => new Promise((r) => setTimeout(r, 5));
const words = vi.fn();
let sent: string[];
let hear: (text: string) => string;

function start() {
  return new PieceRecorder({} as MediaStream, async (sound) => {
    const text = await sound.text();
    sent.push(text);
    return hear(text);
  }, words);
}

beforeEach(() => {
  FakeRecorder.all = [];
  sent = [];
  hear = (text) => text;
  words.mockClear();
  vi.stubGlobal('MediaRecorder', FakeRecorder);
});
afterEach(() => vi.unstubAllGlobals());

/** `seconds` of talking, then a pause. */
async function talk(pieces: PieceRecorder, text: string, from: number, seconds: number) {
  pieces.resumed();
  pieces.talking(from * 1000);
  say(text);
  pieces.paused((from + seconds) * 1000);
  await settle();
}

describe('PieceRecorder', () => {
  it('hears a short message once, during the pause', async () => {
    const pieces = start();
    await talk(pieces, 'hello', 0, 2);
    expect(words).toHaveBeenCalledWith('hello');
    expect(await pieces.finish(() => {})).toBe('hello');
    expect(sent).toEqual(['hello']);
  });

  it('sends a long story in pieces, each once, and loses nothing', async () => {
    const pieces = start();
    for (let i = 0; i < 6; i++) await talk(pieces, `part${i}`, i * 20, 15);
    expect(await pieces.finish(() => {})).toBe('part0 part1 part2 part3 part4 part5');
    expect(sent).toHaveLength(6);
  });

  it('adds the short end of a story', async () => {
    const pieces = start();
    await talk(pieces, 'long', 0, 15);
    pieces.resumed();
    say('end');
    expect(await pieces.finish(() => {})).toBe('long end');
  });

  it('limits the tries when somebody pauses a lot', async () => {
    const pieces = start();
    for (let i = 0; i < 5; i++) await talk(pieces, `${i}`, i * 2, 1);
    expect(await pieces.finish(() => {})).toBe('01234');
    expect(sent).toHaveLength(3);
  });

  it('tries a piece again, and keeps the rest when it still fails', async () => {
    hear = (text) => {
      if (text === 'bad') throw new Error('no');
      return text;
    };
    const pieces = start();
    await talk(pieces, 'good', 0, 15);
    await talk(pieces, 'bad', 20, 15);
    expect(await pieces.finish(() => {})).toBe('good');
    expect(sent).toEqual(['good', 'bad', 'bad']);
  });

  it('says so when nothing could be heard', async () => {
    hear = () => { throw new Error('no'); };
    const pieces = start();
    await talk(pieces, 'bad', 0, 15);
    await expect(pieces.finish(() => {})).rejects.toThrow('no');
  });
});
