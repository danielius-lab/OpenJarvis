/**
 * Jarvis's voice when the server has no text-to-speech backend: the voices
 * built into the browser, shaped by the voice, depth and speed in Settings.
 */

export interface VoicePrefs {
  /** Browser voice name; '' picks the best available Jarvis-like voice. */
  voiceName: string;
  /** Server voice id; '' uses the server's default. */
  serverVoice: string;
  /** 0.5 (deep) to 1.5 (high). */
  voicePitch: number;
  /** 0.6 (slow) to 1.6 (fast). */
  voiceRate: number;
}

export const DEFAULT_VOICE_PREFS: VoicePrefs = {
  voiceName: '',
  serverVoice: '',
  voicePitch: 0.8,
  voiceRate: 1.05,
};

type VoiceLike = Pick<SpeechSynthesisVoice, 'name' | 'lang' | 'localService'>;

const MALE_NAMES =
  /\b(george|ryan|daniel|arthur|thomas|oliver|david|mark|guy|christopher|eric|alex|fred|male)\b/i;

export function browserVoiceSupported(): boolean {
  return typeof window !== 'undefined'
    && 'speechSynthesis' in window
    && typeof SpeechSynthesisUtterance !== 'undefined';
}

/**
 * Choose a voice: the saved one, else a calm British male, else the closest.
 * On-device voices outrank online ones, which send the text to the browser's
 * maker; those are used only when picked by name or when nothing else exists.
 */
export function pickVoice<T extends VoiceLike>(voices: T[], preferredName: string): T | undefined {
  const saved = preferredName && voices.find((v) => v.name === preferredName);
  if (saved) return saved;
  const score = (v: T) => {
    const lang = v.lang.replace('_', '-').toLowerCase();
    return (v.localService ? 8 : 0)
      + (lang.startsWith('en') ? 4 : 0)
      + (MALE_NAMES.test(v.name) ? 2 : 0)
      + (lang === 'en-gb' ? 1 : 0);
  };
  return [...voices].sort((a, b) => score(b) - score(a))[0];
}

/** Split at sentence ends: Chrome cuts off utterances that run too long. */
export function splitForSpeech(text: string, max = 200): string[] {
  const chunks: string[] = [];
  let current = '';
  const flush = () => {
    if (current.trim()) chunks.push(current.trim());
    current = '';
  };
  for (const sentence of text.match(/[^.!?\n]+[.!?\n]*|[.!?\n]+/g) ?? []) {
    if (current.length + sentence.length > max) flush();
    if (sentence.length <= max) {
      current += sentence;
      continue;
    }
    for (const word of sentence.split(/\s+/)) {
      if (current.length + word.length + 1 > max) flush();
      current += (current ? ' ' : '') + word;
    }
  }
  flush();
  return chunks;
}

/** Browsers load their voice list lazily, so wait briefly for it. */
export function loadVoices(timeoutMs = 2000): Promise<SpeechSynthesisVoice[]> {
  const synth = window.speechSynthesis;
  const ready = synth.getVoices();
  if (ready.length > 0) return Promise.resolve(ready);
  return new Promise((resolve) => {
    const done = () => {
      clearTimeout(timer);
      synth.removeEventListener('voiceschanged', done);
      resolve(synth.getVoices());
    };
    const timer = setTimeout(done, timeoutMs);
    synth.addEventListener('voiceschanged', done);
  });
}

// Chrome can garbage-collect a playing utterance, and its onend is then lost.
let active: SpeechSynthesisUtterance[] = [];

export function cancelBrowserVoice(): void {
  if (active.length === 0) return;
  active = [];
  window.speechSynthesis.cancel();
}

/** Speak text; the callbacks stay silent once the speech is cancelled. */
export function playBrowserVoice(
  text: string,
  voices: SpeechSynthesisVoice[],
  prefs: VoicePrefs,
  on: { start: () => void; end: () => void; error: (message: string) => void },
): void {
  cancelBrowserVoice();
  const voice = pickVoice(voices, prefs.voiceName);
  if (!voice) {
    on.error('This browser has no voices installed');
    return;
  }
  const mine = splitForSpeech(text).map((chunk) => {
    const u = new SpeechSynthesisUtterance(chunk);
    u.voice = voice;
    u.lang = voice.lang;
    u.pitch = prefs.voicePitch;
    u.rate = prefs.voiceRate;
    return u;
  });
  if (mine.length === 0) {
    on.end();
    return;
  }
  active = mine;
  mine[0].onstart = () => {
    if (active === mine) on.start();
  };
  mine[mine.length - 1].onend = () => {
    if (active !== mine) return;
    active = [];
    on.end();
  };
  for (const u of mine) {
    u.onerror = (e) => {
      if (active !== mine) return;
      cancelBrowserVoice();
      on.error(
        e.error === 'not-allowed' ? 'Click the page once so Jarvis may speak' : 'Playback failed',
      );
    };
    window.speechSynthesis.speak(u);
  }
}
