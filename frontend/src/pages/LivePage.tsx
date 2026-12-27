import { useEffect, useState } from 'react';
import { InputArea } from '../components/Chat/InputArea';
import { JarvisCore } from '../components/Chat/JarvisCore';
import { fetchModels } from '../lib/api';
import { useAppStore } from '../lib/store';
import { useTalkStore } from '../lib/talk';
import { prepareReply, useTtsStore } from '../lib/tts';
import { WAKE_REPLY } from '../lib/wake-line';

const coreSize = () =>
  Math.round(Math.min(window.innerWidth * 0.7, window.innerHeight * 0.6, 460));

/** Only Jarvis and a voice: no messages, no text box. */
export function LivePage() {
  const [prepared, setPrepared] = useState(false);
  const [size, setSize] = useState(coreSize);
  const selectedModel = useAppStore((s) => s.selectedModel);
  const setModels = useAppStore((s) => s.setModels);
  const thinking = useAppStore((s) => s.streamState.isStreaming);
  // The browser's own voice only stands in when his does not come at all.
  const [patient, setPatient] = useState(true);
  const voiceReady = useTtsStore((s) => s.available === true && !(patient && s.usesBrowserVoice));
  const micReady = useTalkStore((s) => s.toggle !== null);

  // Start a new conversation. A chat still being answered goes on by itself.
  useEffect(() => {
    useAppStore.setState({ activeId: null, messages: [] });
    setPrepared(true);
  }, []);

  // He may still be starting: ask again until his mind and voice are there.
  const waking = !selectedModel || !voiceReady;
  const [awake, setAwake] = useState(false);
  useEffect(() => {
    if (!waking && micReady) setAwake(true);
  }, [waking, micReady]);
  useEffect(() => {
    if (awake) void prepareReply(WAKE_REPLY);
  }, [awake]);
  useEffect(() => {
    if (!waking) return;
    const check = () => {
      void useTtsStore.getState().ensureHealth();
      if (!useAppStore.getState().selectedModel) fetchModels().then(setModels).catch(() => {});
    };
    check();
    const timer = setInterval(check, 5000);
    const giveUp = setTimeout(() => setPatient(false), 60_000);
    return () => {
      clearInterval(timer);
      clearTimeout(giveUp);
    };
  }, [waking, setModels]);

  useEffect(() => {
    const resize = () => setSize(coreSize());
    window.addEventListener('resize', resize);
    return () => window.removeEventListener('resize', resize);
  }, []);

  return (
    <div className="relative flex h-full w-full flex-col items-center justify-center overflow-hidden">
      <div className="relative z-10">
        {!awake ? (
          <p role="status" className="text-sm" style={{ color: 'var(--color-text-secondary)' }}>
            Jarvis is waking up...
          </p>
        ) : (
          <JarvisCore size={size} thinking={thinking} />
        )}
      </div>
      {awake && (
        <p className="absolute bottom-4 z-10 text-[11px]" style={{ color: 'var(--color-text-tertiary)' }}>
          {selectedModel.startsWith('groq/')
            ? 'Online: your voice is sent to Groq'
            : 'Private: your voice stays on this server'}
        </p>
      )}
      {/* The chat box runs the conversation; here it only works unseen. */}
      <div hidden>{prepared && <InputArea voiceOnly />}</div>
    </div>
  );
}
