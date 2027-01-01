import { useState, useCallback, useRef, useEffect } from 'react';
import { transcribeAudio, fetchSpeechHealth } from '../lib/api';
import { useAppStore } from '../lib/store';
import { createPauseDetector, setMicLevel } from '../lib/talk';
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
  onPause: (verdict: 'quiet' | 'resumed') => void,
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
    const verdict = check(level, performance.now());
    if (verdict === 'quiet' || verdict === 'resumed') onPause(verdict);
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
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const streamRef = useRef<MediaStream | null>(null);
  const stopWatchingRef = useRef<(() => void) | null>(null);
  /** The words so far, worked out during a pause; null once there is more. */
  const earlyRef = useRef<Promise<string> | null>(null);
  const earlyBusyRef = useRef(false);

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

      const recorder = new MediaRecorder(stream);
      chunksRef.current = [];

      recorder.ondataavailable = (e) => {
        if (e.data.size > 0) chunksRef.current.push(e.data);
      };

      earlyRef.current = null;
      recorder.start();
      mediaRecorderRef.current = recorder;
      setState('recording');
      stopWatchingRef.current = watchMicrophone(stream, onEnd, (verdict) => {
        earlyRef.current = null;
        // One at a time: a slow computer would only fall further behind.
        if (verdict === 'resumed' || earlyBusyRef.current) return;
        // Runs after the handler above has stored the newest sound.
        recorder.addEventListener('dataavailable', () => {
          if (recorder.state !== 'recording') return;
          earlyBusyRef.current = true;
          const early = transcribe(new Blob(chunksRef.current, { type: recorder.mimeType || 'audio/webm' }));
          earlyRef.current = early;
          early
            .then((text) => {
              // This line is complete: there is no need to wait for more.
              const current = earlyRef.current === early && mediaRecorderRef.current === recorder;
              if (current && recorder.state === 'recording' && isWakeLine(text)) onEnd('done');
            })
            .catch(() => {}) // The whole recording is tried at the end.
            .finally(() => { earlyBusyRef.current = false; });
        }, { once: true });
        recorder.requestData();
      }, noSpeechMs);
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
    const recorder = mediaRecorderRef.current;
    if (recorder?.state === 'recording') {
      recorder.onstop = null;
      recorder.stop();
    }
    releaseMicrophone();
    setState('idle');
  }, [releaseMicrophone]);

  const stopRecording = useCallback(async (): Promise<string> => {
    return new Promise((resolve, reject) => {
      const recorder = mediaRecorderRef.current;
      if (!recorder || recorder.state !== 'recording') {
        reject(new Error('Not recording'));
        return;
      }

      const early = earlyRef.current;
      earlyRef.current = null;
      recorder.onstop = async () => {
        setState('transcribing');

        releaseMicrophone();

        const blob = new Blob(chunksRef.current, { type: recorder.mimeType || 'audio/webm' });
        chunksRef.current = [];

        try {
          const text = (await early?.catch(() => null)) ?? (await transcribe(blob));
          setState('idle');
          resolve(text);
        } catch (err) {
          setState('idle');
          const msg = err instanceof Error ? err.message : 'Transcription failed';
          setError(msg);
          reject(err);
        }
      };

      recorder.stop();
    });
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
