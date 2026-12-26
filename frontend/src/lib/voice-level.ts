/** How loud Jarvis is right now, so the core can move with his voice. */

const STEP_S = 0.05;

let envelope: number[] | null = null;
let audio: HTMLAudioElement | null = null;

/** Loudness per 50 ms, scaled so the loudest moment is 1. */
export function toEnvelope(samples: Float32Array, sampleRate: number): number[] {
  const size = Math.max(1, Math.round(sampleRate * STEP_S));
  const levels: number[] = [];
  for (let i = 0; i < samples.length; i += size) {
    const end = Math.min(i + size, samples.length);
    let sum = 0;
    for (let j = i; j < end; j++) sum += samples[j] * samples[j];
    levels.push(Math.sqrt(sum / (end - i)));
  }
  const peak = levels.reduce((a, b) => Math.max(a, b), 0);
  return peak > 0 ? levels.map((l) => l / peak) : levels;
}

/**
 * Follow an audio element. The sound is measured from a decoded copy instead of
 * being routed through Web Audio, which could mute playback if it is blocked.
 */
export function followVoice(el: HTMLAudioElement, blob: Blob): void {
  audio = el;
  envelope = null;
  if (typeof OfflineAudioContext === 'undefined') return;
  void blob
    .arrayBuffer()
    .then((data) => new OfflineAudioContext(1, 1, 24000).decodeAudioData(data))
    .then((decoded) => {
      if (audio === el) envelope = toEnvelope(decoded.getChannelData(0), decoded.sampleRate);
    })
    .catch(() => {});
}

export function unfollowVoice(): void {
  audio = null;
  envelope = null;
}

/** 0 to 1. Browser voices cannot be measured, so they get a speech-like wave. */
export function getVoiceLevel(now: number): number {
  if (audio && envelope) return envelope[Math.floor(audio.currentTime / STEP_S)] ?? 0;
  return 0.45 + 0.3 * Math.sin(now / 90) + 0.2 * Math.sin(now / 37);
}
