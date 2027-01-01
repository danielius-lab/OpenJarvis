import { useEffect, useState } from 'react';
import { InputArea } from '../components/Chat/InputArea';
import { JarvisCore } from '../components/Chat/JarvisCore';
import { CoreSystems, Orbits, StatusStrip, SystemMonitor, TalkBar } from '../components/CommandCenter';
import { fetchModels, findServerProblem, getBase } from '../lib/api';
import { useAppStore } from '../lib/store';
import { useTalkStore } from '../lib/talk';
import { prepareReply, useTtsStore } from '../lib/tts';
import { WAKE_REPLY } from '../lib/wake-line';
import { useClap } from '../hooks/useClap';

const coreSize = () =>
  Math.round(Math.min(
    window.innerWidth >= 1280 ? (window.innerWidth - 780) * 0.5 : window.innerWidth * 0.5,
    window.innerHeight * 0.38,
    340,
  ));

/** Jarvis's control room: talk to him here; there are no messages to read. */
export function LivePage() {
  const [prepared, setPrepared] = useState(false);
  const [size, setSize] = useState(coreSize);
  const selectedModel = useAppStore((s) => s.selectedModel);
  const setModels = useAppStore((s) => s.setModels);
  const thinking = useAppStore((s) => s.streamState.isStreaming);
  // The browser's own voice only stands in when his does not come at all.
  const [patient, setPatient] = useState(true);
  const voiceReady = useTtsStore((s) => s.available === true && !(patient && s.usesBrowserVoice));
  const muted = useTalkStore((s) => s.muted);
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
  // Nothing works without the server, so name that problem first.
  const [serverProblem, setServerProblem] = useState<string | null>(null);
  useEffect(() => {
    if (awake) return;
    let stopped = false;
    const check = () => {
      void findServerProblem().then((problem) => { if (!stopped) setServerProblem(problem); });
    };
    check();
    const timer = setInterval(check, 10_000);
    return () => {
      stopped = true;
      clearInterval(timer);
    };
  }, [awake]);
  // Say what is missing once waiting takes longer than usual.
  const [waited, setWaited] = useState(0);
  useEffect(() => {
    if (awake) return;
    const timer = setInterval(() => setWaited((s) => s + 5), 5000);
    return () => clearInterval(timer);
  }, [awake]);
  const missing = [
    !selectedModel && 'his brain',
    !voiceReady && 'his voice',
    !micReady && 'his hearing',
  ].filter(Boolean).join(', ');
  useEffect(() => {
    if (awake) void prepareReply(WAKE_REPLY);
  }, [awake]);
  useClap(awake);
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
    <div className="cc-page">
      <StatusStrip ready={awake} />
      <div className="cc-grid">
        <CoreSystems voiceReady={voiceReady} micReady={micReady} />
        <section className="cc-stage" aria-label="Jarvis">
          <Orbits />
          <div className="relative z-10">
            {!awake ? (
              <div role="status" className="text-sm text-center" style={{ color: 'var(--color-text-secondary)' }}>
                <p className="cc-heading">Jarvis is waking up...</p>
                {serverProblem ? (
                  <p className="mt-2 text-xs max-w-xs mx-auto">{serverProblem}.</p>
                ) : waited >= 10 && missing && (
                  <p className="mt-2 text-xs">Waiting for {missing}.</p>
                )}
                {serverProblem && getBase() && (
                  <button
                    type="button"
                    className="cc-fix"
                    onClick={() => {
                      useAppStore.getState().updateSettings({ apiUrl: '', apiKey: '' });
                      window.location.reload();
                    }}
                  >
                    Use this page's own server
                  </button>
                )}
                {waited >= 120 && (
                  <p className="mt-2 text-xs">
                    This is taking too long. Refresh the page, or stop and reopen the codespace.
                  </p>
                )}
              </div>
            ) : (
              <JarvisCore size={size} thinking={thinking} showLabel={false} />
            )}
          </div>
        </section>
        <SystemMonitor thinking={thinking} />
      </div>
      {awake && <TalkBar thinking={thinking} />}
      <p className="cc-note">
        {!awake ? '\u00a0' : muted ? 'Muted: he hears nothing and says nothing, also when you clap'
          : selectedModel.startsWith('groq/')
          ? 'Online: your voice is sent to Groq'
          : 'Private: your voice stays on this server'}
      </p>
      {/* The chat box runs the conversation; here it only works unseen. */}
      <div hidden>{prepared && <InputArea voiceOnly />}</div>
    </div>
  );
}
