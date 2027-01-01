import { useEffect, useRef, useState } from 'react';
import { AudioLines, Brain, Ear, Mic, MicOff, Server, type LucideIcon } from 'lucide-react';
import { fetchSpeechHealth, fetchSystemStats, type SystemStats } from '../lib/api';
import { useAppStore } from '../lib/store';
import { getMicLevel, useTalkStore } from '../lib/talk';
import { useTtsStore } from '../lib/tts';
import { getVoiceLevel } from '../lib/voice-level';
import { useJarvis } from './Chat/JarvisCore';

/** Everything here shows something real; nothing is made up for the looks. */

export function StatusStrip({ ready }: { ready: boolean }) {
  const [now, setNow] = useState(() => new Date());
  // The button that opens the menu sits in this corner.
  const menuOpen = useAppStore((s) => s.sidebarOpen);
  const timeZone = useAppStore((s) => s.settings.timeZone) || undefined;
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(timer);
  }, []);
  return (
    <header className="cc-strip" style={{ paddingLeft: menuOpen ? 0 : 44 }}>
      <span className="cc-chip" data-state={ready ? 'ok' : 'wait'}>
        System <b>{ready ? 'Online' : 'Starting'}</b>
      </span>
      <div className="text-center">
        <div className="cc-date">
          {now.toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric', timeZone })}
        </div>
        <div className="cc-clock">{now.toLocaleTimeString('en-GB', { timeZone })}</div>
      </div>
      <span className="cc-brand">J.A.R.V.I.S.</span>
    </header>
  );
}

function Row({ icon: Icon, name, value, ok }: { icon: LucideIcon; name: string; value: string; ok: boolean }) {
  return (
    <li className="cc-row" data-state={ok ? 'ok' : 'wait'}>
      <span className="cc-row-icon"><Icon size={16} aria-hidden="true" /></span>
      <span className="min-w-0">
        <span className="block text-[13px] truncate">{name}</span>
        <span className="cc-row-value" title={value}>{value}</span>
      </span>
    </li>
  );
}

export function CoreSystems({ voiceReady, micReady }: { voiceReady: boolean; micReady: boolean }) {
  const model = useAppStore((s) => s.selectedModel);
  const engine = useAppStore((s) => s.serverInfo?.engine);
  const browserVoice = useTtsStore((s) => s.usesBrowserVoice);
  const online = model.startsWith('groq/');
  const [problem, setProblem] = useState('');

  // Say why he cannot hear, and notice when he can again.
  useEffect(() => {
    if (micReady) return;
    const check = () => {
      fetchSpeechHealth()
        .then((h) => setProblem(h.available ? '' : h.reason ?? ''))
        .catch(() => {});
    };
    check();
    const timer = setInterval(check, 10_000);
    return () => clearInterval(timer);
  }, [micReady]);

  return (
    <section className="cc-panel" aria-label="Core systems">
      <h2 className="cc-heading">Core systems</h2>
      <ul className="flex flex-col gap-2">
        <Row icon={Brain} name="Brain" ok={!!model} value={model ? model.split('/').pop()! : 'Starting'} />
        <Row icon={Ear} name="Hearing" ok={micReady} value={micReady ? (online ? 'Online, Groq' : 'On this server') : problem || 'Starting'} />
        <Row icon={AudioLines} name="Voice" ok={voiceReady} value={voiceReady ? (browserVoice ? 'Browser voice' : 'Jarvis voice') : 'Starting'} />
        <Row icon={Server} name="Server" ok={!!engine} value={engine ? 'Connected' : 'Connecting'} />
      </ul>
    </section>
  );
}

const ROUND = 2 * Math.PI * 26;

function Gauge({ name, value }: { name: string; value: number | null }) {
  const level = value === null ? 'none' : value >= 90 ? 'high' : value >= 75 ? 'raised' : 'normal';
  return (
    <div className="cc-gauge" data-level={level}>
      <svg viewBox="0 0 64 64" aria-hidden="true">
        <circle cx="32" cy="32" r="26" className="cc-gauge-track" />
        <circle
          cx="32" cy="32" r="26" className="cc-gauge-value"
          strokeDasharray={ROUND} strokeDashoffset={ROUND * (1 - (value ?? 0) / 100)}
        />
      </svg>
      <span className="cc-gauge-text">
        <span>{name}</span>
        <b>{value === null ? '--' : `${Math.round(value)}%`}</b>
      </span>
    </div>
  );
}

export function SystemMonitor({ thinking }: { thinking: boolean }) {
  const [stats, setStats] = useState<SystemStats | null>(null);
  const answers = useAppStore((s) => s.messages.filter((m) => m.role === 'assistant').length);
  const { mode } = useJarvis(thinking);
  const startedAt = useRef<number | null>(null);
  const [seconds, setSeconds] = useState<number | null>(null);

  useEffect(() => {
    const check = () => {
      if (!document.hidden) fetchSystemStats().then(setStats).catch(() => setStats(null));
    };
    check();
    const timer = setInterval(check, 5000);
    return () => clearInterval(timer);
  }, []);

  // From the end of the question until his voice starts.
  useEffect(() => {
    if (mode === 'thinking') startedAt.current ??= performance.now();
    else {
      if (mode === 'speaking' && startedAt.current !== null) {
        setSeconds((performance.now() - startedAt.current) / 1000);
      }
      startedAt.current = null;
    }
  }, [mode]);

  return (
    <section className="cc-panel" aria-label="System monitor">
      <h2 className="cc-heading">System monitor</h2>
      <div className="grid grid-cols-3 gap-2">
        <Gauge name="CPU" value={stats?.cpu ?? null} />
        <Gauge name="RAM" value={stats?.memory ?? null} />
        <Gauge name="Disk" value={stats?.disk ?? null} />
      </div>
      <h2 className="cc-heading mt-5">This talk</h2>
      <dl className="cc-facts">
        <div><dt>Answers</dt><dd>{answers}</dd></div>
        <div><dt>Last answer took</dt><dd>{seconds === null ? '--' : `${seconds.toFixed(1)} s`}</dd></div>
      </dl>
    </section>
  );
}

/** Slow rings and satellites behind the core. */
export function Orbits() {
  return (
    <svg className="cc-orbits" viewBox="-200 -200 400 400" aria-hidden="true">
      <circle r="150" className="cc-orbit-ticks" />
      <circle r="172" className="cc-orbit-line" />
      <path d="M-172 0A172 172 0 0 1 -86 -149M172 0A172 172 0 0 1 86 149" className="cc-orbit-arc" />
      {[[20, 38], [-28, 52], [75, 64]].map(([tilt, time]) => (
        <g key={tilt} transform={`rotate(${tilt})`}>
          <ellipse rx="190" ry="62" className="cc-orbit-line" />
          <circle r="3.5" className="cc-satellite">
            <animateMotion dur={`${time}s`} repeatCount="indefinite" path="M-190 0a190 62 0 1 0 380 0a190 62 0 1 0 -380 0" />
          </circle>
        </g>
      ))}
    </svg>
  );
}

const BARS = Array.from({ length: 26 }, (_, i) => 0.35 + 0.65 * Math.abs(Math.sin(i * 1.7) * Math.cos(i * 0.6)));

function Wave() {
  return (
    <span className="cc-wave" aria-hidden="true">
      {BARS.map((height, i) => <i key={i} style={{ '--h': height } as React.CSSProperties} />)}
    </span>
  );
}

/** One press and he neither hears nor speaks; another and he listens again. */
function MuteButton() {
  const muted = useTalkStore((s) => s.muted);
  const setMuted = useTalkStore((s) => s.setMuted);
  const toggle = useTalkStore((s) => s.toggle);
  const Icon = muted ? MicOff : Mic;
  return (
    <button
      type="button"
      className="cc-mute"
      data-muted={muted}
      disabled={!setMuted}
      onClick={() => (muted && toggle ? toggle() : setMuted?.(!muted))}
    >
      <Icon size={18} aria-hidden="true" />
      {muted ? 'Unmute' : 'Mute'}
    </button>
  );
}

export function TalkBar({ thinking }: { thinking: boolean }) {
  const { mode, label, canTap, tap } = useJarvis(thinking);
  const ref = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el || (mode !== 'speaking' && mode !== 'listening')) return;
    let frame = 0;
    let level = 0;
    const tick = (now: number) => {
      const target = mode === 'speaking' ? getVoiceLevel(now) : getMicLevel();
      level += (Math.max(0, target) - level) * 0.4;
      el.style.setProperty('--level', level.toFixed(3));
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(frame);
      el.style.removeProperty('--level');
    };
  }, [mode]);

  return (
    <div className="cc-controls">
      <button ref={ref} type="button" className="cc-talk" data-mode={mode} disabled={!canTap} onClick={tap}>
        <Wave />
        <span className="cc-talk-text">
          <span className="cc-talk-title"><Mic size={15} aria-hidden="true" /> Talk to Jarvis</span>
          <span role="status">{label}</span>
        </span>
        <Wave />
      </button>
      <MuteButton />
    </div>
  );
}
