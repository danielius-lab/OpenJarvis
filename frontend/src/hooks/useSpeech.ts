import { useState, useCallback, useRef, useEffect } from 'react';
import { transcribeAudio, fetchSpeechHealth } from '../lib/api';
import { useAppStore } from '../lib/store';
import { PieceRecorder } from '../lib/pieces';
import { createPauseDetector, setMicLevel, SPEECH_LEVEL } from '../lib/talk';
import { isWakeLine } from '../lib/wake-line';

/**
 * Always English, like his voice: left to guess, he takes an accent for another
 * language and writes nonsense. The hint teaches him his name.
 * Noise can come back as the hint itself, so it must be something nobody says.
 */
const HINT = "The assistant's name is Jarvis.";
const HINT_ECHO = /the assistant['\u2019]s name is jarvis\W*/gi;
const HEARING = { language: 'en', hotwords: HINT };

function transcribe(blob: Blob) {
  return transcribeAudio(blob, undefined, {
    ...HEARING,
    // Choosing a local model keeps the recordings private as well.
    online: useAppStore.getState().selectedModel.startsWith('groq/'),
  }).then((result) => result.text.replace(HINT_ECHO, '').trim());
}

export type SpeechState = 'idle' | 'recording' | 'transcribing';

/** Watch loudness: report pauses, and once when the speaker has finished. */
function watchMicrophone(
  stream: MediaStream,
  onEnd: (verdict: 'done' | 'silent') => void,
  pieces: PieceRecorder,
  noSpeechMs?: number,
) {
  const context = new AudioContext();
  const analyser = context.createAnalyser();
  analyser.fftSize = 1024;
  context.createMediaStreamSource(stream).connect(analyser);
  const samples = new Float32Array(analyser.fftSize);
  const check = createPauseDetector(performance.now(), noSpeechMs);
  // A timer, not animation frames: those stop when the tab is in the background.
  const timer = setInterval(() => {
    analyser.getFloatTimeDomainData(samples);
    const rms = Math.sqrt(samples.reduce((sum, v) => sum + v * v, 0) / samples.length);
    const level = Math.min(1, rms * 8);
    setMicLevel(level);
    const now = performance.now();
    if (level >= SPEECH_LEVEL) pieces.talking(now);
    const verdict = check(level, now);
    if (verdict === 'quiet') pieces.paused(now);
    else if (verdict === 'resumed') pieces.resumed();
    else if (verdict) {
      stop();
      onEnd(verdict);
    }
  }, 50);
  const stop = () => {
    clearInterval(timer);
    setMicLevel(0);
    if (context.state !== 'closed') void context.close();
  };
  return stop;
}

export function useSpeech() {
  const [state, setState] = useState<SpeechState>('idle');
  const [error, setError] = useState<string | null>(null);
  const [available, setAvailable] = useState(false);
  const piecesRef = useRef<PieceRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const stopWatchingRef = useRef<(() => void) | null>(null);

  const releaseMicrophone = useCallback(() => {
    stopWatchingRef.current?.();
    stopWatchingRef.current = null;
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
  }, []);

  // Leaving the page must not leave the microphone on.
  useEffect(() => releaseMicrophone, [releaseMicrophone]);

  // Check if speech backend is available on mount,
  // and again until it is: the server may still be starting.
  useEffect(() => {
    if (available) return;
    const check = () => {
      fetchSpeechHealth()
        .then((health) => setAvailable(health.available))
        .catch(() => {});
    };
    check();
    const timer = setInterval(check, 5000);
    return () => clearInterval(timer);
  }, [available]);

  const startRecording = useCallback(async (
    onEnd: (verdict: 'done' | 'silent') => void,
    noSpeechMs?: number,
  ): Promise<boolean> => {
    setError(null);

    if (!navigator.mediaDevices?.getUserMedia) {
      setError('Microphone not supported in this browser');
      return false;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;

      const pieces = new PieceRecorder(stream, transcribe, (text) => {
        // This line is complete: there is no need to wait for more.
        if (piecesRef.current === pieces && isWakeLine(text)) onEnd('done');
      });
      piecesRef.current = pieces;
      setState('recording');
      stopWatchingRef.current = watchMicrophone(stream, onEnd, pieces, noSpeechMs);
      return true;
    } catch {
      releaseMicrophone();
      setError('Microphone blocked. Allow it from the icon beside the address bar.');
      setState('idle');
      return false;
    }
  }, [releaseMicrophone]);

  /** Stop without transcribing, for when nothing was said. */
  const cancelRecording = useCallback(() => {
    piecesRef.current?.cancel();
    piecesRef.current = null;
    releaseMicrophone();
    setState('idle');
  }, [releaseMicrophone]);

  const stopRecording = useCallback(async (): Promise<string> => {
    const pieces = piecesRef.current;
    if (!pieces) throw new Error('Not recording');
    piecesRef.current = null;
    setState('transcribing');
    try {
      return await pieces.finish(releaseMicrophone);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Transcription failed');
      throw err;
    } finally {
      setState('idle');
    }
  }, [releaseMicrophone]);

  return {
    state,
    error,
    available,
    startRecording,
    stopRecording,
    cancelRecording,
    isRecording: state === 'recording',
    isTranscribing: state === 'transcribing',
  };
}
