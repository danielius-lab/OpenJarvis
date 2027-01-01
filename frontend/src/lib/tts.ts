import { create } from 'zustand';
import { followVoice, unfollowVoice } from './voice-level';
import { synthesizeSpeech, fetchTtsHealth } from './api';
import { toSpeakableText } from './message-text';
import { takeSentences } from './sentences';
import {
  browserVoiceSupported,
  cancelBrowserVoice,
  DEFAULT_VOICE_PREFS,
  loadVoices,
  playBrowserVoice,
  type VoicePrefs,
} from './browser-voice';

export type TtsState = 'idle' | 'loading' | 'speaking';

/**
 * Voice output is a single shared resource: one utterance at a time, for the
 * whole app. The state lives in one store rather than per component, because a
 * per-component hook would give every message its own audio element -- two
 * replies would then talk over each other, and autoplay would make that the
 * normal case rather than the exception.
 */
export interface SpokenReply {
  /** Pass everything written so far; finished sentences are spoken in order. */
  feed: (text: string) => void;
  /** The reply is complete: speak whatever is left. */
  finish: (text: string) => void;
}

interface TtsStore {
  state: TtsState;
  /** id of the message currently loading or speaking, if any. */
  speakingId: string | null;
  error: string | null;
  /** Message whose read-aloud attempt failed, if any. */
  errorId: string | null;
  /** null until the health probe has answered. */
  available: boolean | null;
  /** The server has no voice, so the browser's own voices are used. */
  usesBrowserVoice: boolean;
  /** Voices the server offers; empty when it does not say. */
  serverVoices: string[];
  /** Last message spoken by autoplay, so a re-render never repeats it. */
  autoSpokenId: string | null;
  speak: (id: string, text: string) => Promise<void>;
  /** Speak a reply while it is still being written, sentence by sentence. */
  startReply: (id: string) => SpokenReply;
  stop: () => void;
  ensureHealth: () => Promise<void>;
  /** Ask again, after the voices on the server changed. */
  refreshHealth: () => Promise<void>;
  markAutoSpoken: (id: string) => void;
}

// Playback handles are not render state -- keeping them out of the store avoids
// re-rendering every subscriber when an audio element is swapped.
let audio: HTMLAudioElement | null = null;
let objectUrl: string | null = null;
let controller: AbortController | null = null;
let token = 0;
let healthProbe: Promise<void> | null = null;

/** Read the saved voice; importing the app store here would be circular. */
function savedVoicePrefs(): VoicePrefs {
  try {
    const saved = JSON.parse(localStorage.getItem('openjarvis-settings') || '{}');
    return { ...DEFAULT_VOICE_PREFS, ...saved };
  } catch {
    return DEFAULT_VOICE_PREFS;
  }
}

/** Leave the server's own defaults alone unless it lists its voices. */
function serverVoiceOptions(voices: string[]): { voiceId?: string; speed?: number } {
  if (voices.length === 0) return {};
  const { serverVoice, voiceRate } = savedVoicePrefs();
  return {
    voiceId: voices.includes(serverVoice) ? serverVoice : undefined,
    speed: voiceRate,
  };
}

/** Only a stream ending in the active conversation may trigger autoplay. */
export function shouldAutoplayFinishedReply(
  previousStreamingConversationId: string | null,
  activeId: string | null,
  streamIsActive: boolean,
  lastMessage: { id: string; role: string } | undefined,
  autoSpokenId: string | null,
): boolean {
  return previousStreamingConversationId !== null
    && previousStreamingConversationId === activeId
    && !streamIsActive
    && lastMessage !== undefined
    && lastMessage.role === 'assistant'
    && lastMessage.id !== autoSpokenId;
}

/** Clips made in advance, by text and voice. */
const prepared = new Map<string, Promise<Blob>>();

function makeClip(text: string, voices: string[], signal?: AbortSignal): Promise<Blob> {
  const options = serverVoiceOptions(voices);
  return prepared.get(JSON.stringify([text, options])) ?? synthesizeSpeech(text, { ...options, signal });
}

/** Have his voice ready for a reply known in advance. */
export async function prepareReply(text: string): Promise<void> {
  const { available, usesBrowserVoice, serverVoices } = useTtsStore.getState();
  if (!available || usesBrowserVoice) return;
  const options = serverVoiceOptions(serverVoices);
  for (const sentence of takeSentences(text, 0, true).sentences) {
    const speakable = toSpeakableText(sentence);
    const key = JSON.stringify([speakable, options]);
    if (prepared.has(key)) continue;
    const clip = synthesizeSpeech(speakable, options);
    prepared.set(key, clip);
    // One after the other; a failed one is simply made when it is needed.
    await clip.catch(() => prepared.delete(key));
  }
}

function releaseClip(): void {
  if (audio) {
    // Detach first: clearing src re-runs the media load algorithm, which fails
    // on an empty source and dispatches an `error` event. With the handler
    // still attached that surfaces as a bogus "Playback failed" after every
    // successful utterance.
    audio.onended = null;
    audio.onerror = null;
    audio.pause();
    audio.src = '';
    audio = null;
  }
  if (objectUrl) {
    URL.revokeObjectURL(objectUrl);
    objectUrl = null;
  }
}

function teardown(): void {
  cancelBrowserVoice();
  unfollowVoice();
  releaseClip();
  if (controller) {
    controller.abort();
    controller = null;
  }
}

export const useTtsStore = create<TtsStore>((set, get) => ({
  state: 'idle',
  speakingId: null,
  error: null,
  errorId: null,
  available: null,
  usesBrowserVoice: false,
  serverVoices: [],
  autoSpokenId: null,

  ensureHealth: () => {
    if (healthProbe) return healthProbe;
    healthProbe = fetchTtsHealth()
      .then((health) => {
        const fallback = !health.available && browserVoiceSupported();
        set({
          available: health.available || fallback,
          usesBrowserVoice: fallback,
          serverVoices: health.voices ?? [],
        });
        if (!health.available) healthProbe = null;
      })
      .catch(() => {
        const fallback = browserVoiceSupported();
        set({ available: fallback, usesBrowserVoice: fallback });
        healthProbe = null;
      });
    return healthProbe;
  },

  refreshHealth: () => {
    healthProbe = null;
    prepared.clear();
    return get().ensureHealth();
  },

  markAutoSpoken: (id: string) => set({ autoSpokenId: id }),

  speak: async (id: string, text: string) => {
    const trimmed = toSpeakableText(text);
    if (!trimmed) return;

    // Bump before teardown so a synthesis still in flight is both aborted and
    // fenced off by the token, even if the abort loses the race.
    token += 1;
    const mine = token;
    teardown();
    set({ state: 'loading', speakingId: id, error: null, errorId: null });

    if (get().usesBrowserVoice) {
      const voices = await loadVoices();
      if (mine !== token) return;
      playBrowserVoice(trimmed, voices, savedVoicePrefs(), {
        start: () => set({ state: 'speaking' }),
        end: () => set({ state: 'idle', speakingId: null }),
        error: (message) =>
          set({ state: 'idle', speakingId: null, error: message, errorId: id }),
      });
      return;
    }

    const ac = new AbortController();
    controller = ac;

    try {
      const blob = await synthesizeSpeech(trimmed, {
        ...serverVoiceOptions(get().serverVoices),
        signal: ac.signal,
      });
      if (mine !== token) return;

      const url = URL.createObjectURL(blob);
      objectUrl = url;
      const el = new Audio(url);
      audio = el;
      followVoice(el, blob);

      el.onended = () => {
        if (mine !== token) return;
        teardown();
        set({ state: 'idle', speakingId: null });
      };
      el.onerror = () => {
        if (mine !== token) return;
        teardown();
        set({ state: 'idle', speakingId: null, error: 'Playback failed', errorId: id });
      };

      await el.play();
      if (mine === token) set({ state: 'speaking', speakingId: id });
    } catch (err) {
      if (mine !== token) return;
      if (err instanceof DOMException && err.name === 'AbortError') return;
      teardown();
      set({
        state: 'idle',
        speakingId: null,
        error: err instanceof Error ? err.message : 'Speech synthesis failed',
        errorId: id,
      });
    }
  },

  startReply: (id: string) => {
    token += 1;
    const mine = token;
    teardown();
    set({ state: 'loading', speakingId: id, autoSpokenId: id, error: null, errorId: null });
    const ac = new AbortController();
    controller = ac;

    const browser = get().usesBrowserVoice;
    const clips: Array<{ text: string; blob: Promise<Blob | null> }> = [];
    // One sentence at a time, but ahead of playback, so there are no gaps.
    let lastBlob: Promise<unknown> = Promise.resolve();
    let position = 0;
    let finished = false;
    let wake: () => void = () => {};

    const add = (text: string, final: boolean) => {
      if (mine !== token || finished) return;
      const { sentences, next } = takeSentences(text, position, final);
      position = next;
      finished = final;
      for (const sentence of sentences) {
        const speakable = toSpeakableText(sentence);
        if (!/[\p{L}\p{N}]/u.test(speakable)) continue;
        const blob = browser
          ? Promise.resolve(null)
          : lastBlob.then(() => makeClip(speakable, get().serverVoices, ac.signal));
        lastBlob = blob;
        // Failures are handled when the clip's turn comes.
        blob.catch(() => {});
        clips.push({ text: speakable, blob });
      }
      wake();
    };

    const playClip = async (clip: { text: string; blob: Promise<Blob | null> }) => {
      const blob = await clip.blob;
      if (mine !== token) return;
      if (!blob) {
        const voices = await loadVoices();
        if (mine !== token) return;
        await new Promise<void>((resolve, reject) => {
          playBrowserVoice(clip.text, voices, savedVoicePrefs(), {
            start: () => set({ state: 'speaking' }),
            end: resolve,
            error: (message) => reject(new Error(message)),
          });
        });
        return;
      }
      releaseClip();
      objectUrl = URL.createObjectURL(blob);
      const el = new Audio(objectUrl);
      audio = el;
      followVoice(el, blob);
      await new Promise<void>((resolve, reject) => {
        el.onended = () => resolve();
        el.onerror = () => reject(new Error('Playback failed'));
        el.play().then(() => {
          if (mine === token) set({ state: 'speaking' });
        }, reject);
      });
    };

    void (async () => {
      try {
        for (let i = 0; mine === token; ) {
          if (i < clips.length) await playClip(clips[i++]);
          else if (finished) break;
          else await new Promise<void>((resolve) => { wake = resolve; });
        }
        if (mine !== token) return;
        teardown();
        set({ state: 'idle', speakingId: null });
      } catch (err) {
        if (mine !== token) return;
        token += 1;
        teardown();
        set({
          state: 'idle',
          speakingId: null,
          error: err instanceof Error ? err.message : 'Speech synthesis failed',
          errorId: id,
        });
      }
    })();

    return { feed: (text) => add(text, false), finish: (text) => add(text, true) };
  },

  stop: () => {
    token += 1;
    teardown();
    set({ state: 'idle', speakingId: null, error: null, errorId: null });
  },
}));

/** Test seam: reset module-level playback handles between cases. */
export function __resetTtsForTests(): void {
  teardown();
  prepared.clear();
  token = 0;
  healthProbe = null;
  useTtsStore.setState({
    state: 'idle',
    speakingId: null,
    error: null,
    errorId: null,
    available: null,
    usesBrowserVoice: false,
    serverVoices: [],
    autoSpokenId: null,
  });
}
