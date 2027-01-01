import { create } from 'zustand';
import type { SpeechState } from '../hooks/useSpeech';

const MUTED_KEY = 'jarvis-muted';

/** For this tab only, so that it outlasts a reload but not a fresh start. */
function wasMuted(): boolean {
  try {
    return sessionStorage.getItem(MUTED_KEY) === '1';
  } catch {
    return false;
  }
}

export function rememberMuted(on: boolean): void {
  useTalkStore.setState({ muted: on });
  try {
    if (on) sessionStorage.setItem(MUTED_KEY, '1');
    else sessionStorage.removeItem(MUTED_KEY);
  } catch {
    // Without storage it lasts until the page reloads.
  }
}

/** Lets the core in the middle of the page drive the chat box's microphone. */
interface TalkStore {
  state: SpeechState;
  /** A spoken conversation is on: Jarvis listens again after each answer. */
  live: boolean;
  /** He was just called, so the next words are for him even without his name. */
  called: boolean;
  /** Start or end the conversation; null while the microphone cannot be used. */
  toggle: (() => void) | null;
  /** Expect words without his name for a moment, after a clap. */
  call: (() => void) | null;
  /** Until he is unmuted: no microphone, no voice, and claps do not count. */
  muted: boolean;
  setMuted: ((on: boolean) => void) | null;
  /** Cut Jarvis off, whether he is thinking or speaking. */
  interrupt: (() => void) | null;
}

export const useTalkStore = create<TalkStore>(() => ({
  state: 'idle',
  live: false,
  called: false,
  toggle: null,
  call: null,
  muted: wasMuted(),
  setMuted: null,
  interrupt: null,
}));

let micLevel = 0;

/** Current microphone loudness, 0 to 1. Polled per frame, so not in the store. */
export const getMicLevel = () => micLevel;
export const setMicLevel = (level: number) => {
  micLevel = level;
};

export const SPEECH_LEVEL = 0.12;
/** A quick answer, but still room for a breath in the middle of a sentence. */
const PAUSE_MS = 1500;
/**
 * Leaves time to work out the words before the pause is over. Not sooner: every
 * short pause would use up one of the few recordings Groq takes for free a day.
 */
const QUIET_MS = 700;
const NO_SPEECH_MS = 30000;
const MAX_MS = 120000;

/**
 * Decide when someone has finished talking: a pause after speech, nothing said
 * at all, or the time limit. Feed it loudness; it answers once with a verdict.
 * Before that, `quiet` marks the start of a pause, so work on the words can
 * begin, and `resumed` means there was more to hear after all.
 */
export function createPauseDetector(start: number, noSpeechMs = NO_SPEECH_MS) {
  let heardAt: number | null = null;
  let soundAt = start;
  let quiet = false;
  return (level: number, now: number): 'done' | 'silent' | 'quiet' | 'resumed' | null => {
    if (level >= SPEECH_LEVEL) heardAt = now;
    // Half as loud: the soft end of a word counts here, though it is too quiet
    // to keep the microphone open.
    if (level >= SPEECH_LEVEL / 2) {
      soundAt = now;
      if (quiet) {
        quiet = false;
        return 'resumed';
      }
    }
    if (heardAt === null) return now - start >= noSpeechMs ? 'silent' : null;
    if (now - heardAt >= PAUSE_MS || now - start >= MAX_MS) return 'done';
    if (!quiet && now - soundAt >= QUIET_MS) {
      quiet = true;
      return 'quiet';
    }
    return null;
  };
}
