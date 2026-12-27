import { create } from 'zustand';
import type { SpeechState } from '../hooks/useSpeech';

/** Lets the core in the middle of the page drive the chat box's microphone. */
interface TalkStore {
  state: SpeechState;
  /** A spoken conversation is on: Jarvis listens again after each answer. */
  live: boolean;
  /** Start or end the conversation; null while the microphone cannot be used. */
  toggle: (() => void) | null;
  /** Cut Jarvis off, whether he is thinking or speaking. */
  interrupt: (() => void) | null;
}

export const useTalkStore = create<TalkStore>(() => ({
  state: 'idle',
  live: false,
  toggle: null,
  interrupt: null,
}));

let micLevel = 0;

/** Current microphone loudness, 0 to 1. Polled per frame, so not in the store. */
export const getMicLevel = () => micLevel;
export const setMicLevel = (level: number) => {
  micLevel = level;
};

const SPEECH_LEVEL = 0.12;
const PAUSE_MS = 650;
const QUIET_MS = 250;
const NO_SPEECH_MS = 30000;
const MAX_MS = 45000;

/**
 * Decide when someone has finished talking: a pause after speech, nothing said
 * at all, or the time limit. Feed it loudness; it answers once with a verdict.
 * Before that, `quiet` marks the start of a pause, so work on the words can
 * begin, and `resumed` means there was more to hear after all.
 */
export function createPauseDetector(start: number) {
  let heardAt: number | null = null;
  let quiet = false;
  let intact = false;
  return (level: number, now: number): 'done' | 'silent' | 'quiet' | 'resumed' | null => {
    if (level >= SPEECH_LEVEL) {
      heardAt = now;
      quiet = false;
    }
    // Half as loud: the soft end of a word counts here, though it is too quiet
    // to keep the microphone open.
    if (intact && level >= SPEECH_LEVEL / 2) {
      intact = false;
      return 'resumed';
    }
    if (heardAt === null) return now - start >= NO_SPEECH_MS ? 'silent' : null;
    if (now - heardAt >= PAUSE_MS || now - start >= MAX_MS) return 'done';
    if (!quiet && now - heardAt >= QUIET_MS) {
      quiet = true;
      intact = true;
      return 'quiet';
    }
    return null;
  };
}
