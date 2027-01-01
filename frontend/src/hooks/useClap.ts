import { useEffect, useRef } from 'react';
import { CLAP_KEY, openedByClap } from '../lib/clap-helper';
import { fetchGreeting, onceHeard } from '../lib/greeting';
import { useTalkStore } from '../lib/talk';
import { prepareReply, useTtsStore } from '../lib/tts';
import { CALL_REPLY, WAKE_REPLY } from '../lib/wake-line';

/** Browsers refuse sound until a key or click; the helper presses one soon. */
const KEY_WAIT_MS = 4000;

/**
 * Say hello and start listening when two claps opened or called Jarvis. On the
 * first clap of the day he tells what the day looks like.
 */
export function useClap(awake: boolean) {
  const welcome = useRef(false);
  useEffect(() => {
    if (openedByClap()) welcome.current = true;
  }, []);

  useEffect(() => {
    if (!awake) return;
    void prepareReply(CALL_REPLY);
    // Look at the day while the page waits for the helper's key.
    let early: Promise<string> | null = null;
    if (welcome.current) {
      early = fetchGreeting();
      void early.then((text) => prepareReply(text));
    }
    const answer = () => {
      const { live, state, muted, toggle, call } = useTalkStore.getState();
      if (muted || !toggle || (live && state !== 'recording')) return;
      const reply = welcome.current ? WAKE_REPLY : CALL_REPLY;
      welcome.current = false;
      // While he waits for his name, a clap calls him just as well.
      if (!live) toggle();
      else call?.();
      const voice = useTtsStore.getState().startReply('clap');
      const greeting = early ?? fetchGreeting();
      early = null;
      void greeting.then((text) => {
        // Somebody may have tapped or left while he was looking.
        const { state: now, speakingId } = useTtsStore.getState();
        if (now !== 'loading' || speakingId !== 'clap') return;
        if (text) onceHeard(text);
        voice.finish(text || reply);
      });
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === CLAP_KEY && !event.repeat) answer();
    };
    window.addEventListener('keydown', onKey);
    const timer = setTimeout(() => {
      if (welcome.current) answer();
    }, navigator.userActivation?.hasBeenActive ? 0 : KEY_WAIT_MS);
    return () => {
      window.removeEventListener('keydown', onKey);
      clearTimeout(timer);
    };
  }, [awake]);
}
