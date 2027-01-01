import { useEffect, useRef } from 'react';
import { CLAP_KEY, noteClap, openedByClap } from '../lib/clap-helper';
import { useTalkStore } from '../lib/talk';
import { prepareReply, useTtsStore } from '../lib/tts';
import { CALL_REPLY, WAKE_REPLY } from '../lib/wake-line';

/** Browsers refuse sound until a key or click; the helper presses one soon. */
const KEY_WAIT_MS = 4000;

/** Say hello and start listening when two claps opened or called Jarvis. */
export function useClap(awake: boolean) {
  const welcome = useRef(false);
  useEffect(() => {
    if (openedByClap()) welcome.current = true;
  }, []);

  useEffect(() => {
    if (!awake) return;
    void prepareReply(CALL_REPLY);
    const answer = () => {
      const { live, state, toggle, interrupt } = useTalkStore.getState();
      if (!toggle || (live && state !== 'recording')) return;
      const reply = welcome.current ? WAKE_REPLY : CALL_REPLY;
      welcome.current = false;
      // While he waits for his name, a clap calls him just as well.
      if (live) interrupt?.();
      else toggle();
      useTtsStore.getState().startReply('clap').finish(reply);
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== CLAP_KEY || event.repeat) return;
      noteClap();
      answer();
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
