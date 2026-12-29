import { useEffect, useRef } from 'react';
import { CLAP_KEY, openedByClap } from '../lib/clap-helper';
import { useTalkStore } from '../lib/talk';
import { prepareReply, useTtsStore } from '../lib/tts';
import { WAKE_REPLY } from '../lib/wake-line';

const CLAP_REPLY = 'Yes, sir?';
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
    void prepareReply(CLAP_REPLY);
    const answer = () => {
      const { live, toggle } = useTalkStore.getState();
      const reply = welcome.current ? WAKE_REPLY : CLAP_REPLY;
      welcome.current = false;
      if (live || !toggle) return;
      toggle();
      useTtsStore.getState().startReply('clap').finish(reply);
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
