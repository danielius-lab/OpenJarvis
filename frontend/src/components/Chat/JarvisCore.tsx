import { useEffect, useRef } from 'react';
import { useTtsStore } from '../../lib/tts';
import { getMicLevel, useTalkStore } from '../../lib/talk';
import { getVoiceLevel } from '../../lib/voice-level';

export type Mode = 'idle' | 'listening' | 'thinking' | 'speaking';

const LABELS: Record<Mode, string> = {
  idle: 'Tap to talk',
  listening: 'Listening... tap to end',
  thinking: 'Thinking...',
  speaking: 'Speaking... tap to stop',
};

/** Outer ring: three arcs of glowing blocks. */
const BLOCKS = [0, 120, 240].flatMap((start) =>
  Array.from({ length: 12 }, (_, i) => start + 10 + i * 9.1),
);

const HEXES = (() => {
  const paths: string[] = [];
  const r = 9;
  for (let row = -4; row <= 4; row++) {
    for (let col = -4; col <= 4; col++) {
      const x = 100 + (col + (row % 2 ? 0.5 : 0)) * r * Math.sqrt(3);
      const y = 100 + row * r * 1.5;
      const points = Array.from({ length: 6 }, (_, k) => {
        const a = (Math.PI / 3) * k + Math.PI / 6;
        return `${(x + r * Math.cos(a)).toFixed(1)},${(y + r * Math.sin(a)).toFixed(1)}`;
      });
      paths.push(`M${points.join('L')}Z`);
    }
  }
  return paths.join('');
})();

/** What Jarvis is doing, and what a tap on him does now. */
export function useJarvis(thinking: boolean) {
  const ttsState = useTtsStore((s) => s.state);
  const talkState = useTalkStore((s) => s.state);
  const live = useTalkStore((s) => s.live);
  const called = useTalkStore((s) => s.called);
  const muted = useTalkStore((s) => s.muted);
  const toggleTalk = useTalkStore((s) => s.toggle);
  const interrupt = useTalkStore((s) => s.interrupt);

  const mode: Mode = ttsState === 'speaking' ? 'speaking'
    : talkState === 'recording' ? 'listening'
    : thinking || talkState === 'transcribing' || ttsState === 'loading' ? 'thinking'
    : 'idle';
  const busy = mode === 'speaking' || (mode === 'thinking' && live);
  return {
    mode,
    label: mode === 'idle' && muted ? 'Muted... tap to unmute'
      : mode === 'idle' && !toggleTalk ? 'Jarvis'
      : mode === 'listening' && !called ? 'Say "Jarvis" to ask... tap to end'
      : LABELS[mode],
    canTap: busy || (toggleTalk !== null && mode !== 'thinking'),
    tap: () => (busy ? interrupt?.() : toggleTalk?.()),
  };
}

/** Jarvis himself: glows at rest, spins while thinking, vibrates as he speaks. */
export function JarvisCore({ size, thinking, showLabel = true }: {
  size: number;
  thinking: boolean;
  showLabel?: boolean;
}) {
  const { mode, label, canTap, tap } = useJarvis(thinking);
  const ref = useRef<HTMLButtonElement>(null);

  // Written straight to the element: re-rendering on every frame would be slow.
  useEffect(() => {
    const el = ref.current;
    if (!el || (mode !== 'speaking' && mode !== 'listening')) return;
    let frame = 0;
    let level = 0;
    const tick = (now: number) => {
      const target = mode === 'speaking' ? getVoiceLevel(now) : getMicLevel();
      level += (Math.max(0, target) - level) * 0.4;
      el.style.setProperty('--level', level.toFixed(3));
      const shake = mode === 'speaking' ? level * size * 0.012 : 0;
      el.style.setProperty('--shake-x', `${(Math.sin(now / 11) * shake).toFixed(2)}px`);
      el.style.setProperty('--shake-y', `${(Math.cos(now / 8) * shake).toFixed(2)}px`);
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(frame);
      for (const name of ['--level', '--shake-x', '--shake-y']) el.style.removeProperty(name);
    };
  }, [mode, size]);

  return (
    <div className="flex flex-col items-center gap-2">
      <button
        ref={ref}
        type="button"
        className="jarvis-core"
        data-mode={mode}
        disabled={!canTap}
        onClick={tap}
        aria-label={label}
        style={{ width: size, height: size }}
      >
        <svg viewBox="0 0 200 200" width="100%" height="100%" aria-hidden="true">
          <defs>
            <radialGradient id="core-disc">
              <stop offset="0" stopColor="#0b4f86" />
              <stop offset="0.6" stopColor="#062a52" />
              <stop offset="1" stopColor="#020a18" />
            </radialGradient>
            <clipPath id="core-clip"><circle cx="100" cy="100" r="52" /></clipPath>
          </defs>
          <circle cx="100" cy="100" r="98" fill="#020a18" />
          <circle cx="100" cy="100" r="96" fill="none" stroke="#1390ff" strokeWidth="1.5" opacity="0.7" />
          <g className="jarvis-core-ring">
            {BLOCKS.map((angle) => (
              <rect
                key={angle} x="96" y="11" width="8" height="19" rx="1.5"
                fill="#25d9ff" transform={`rotate(${angle} 100 100)`}
              />
            ))}
          </g>
          <circle cx="100" cy="100" r="62" fill="none" stroke="#0a6fd1" strokeWidth="7" />
          <circle className="jarvis-core-halo" cx="100" cy="100" r="58" fill="none" stroke="#c9f7ff" strokeWidth="2.5" />
          <circle cx="100" cy="100" r="52" fill="url(#core-disc)" />
          <path d={HEXES} clipPath="url(#core-clip)" fill="none" stroke="#2fb4ff" strokeWidth="0.8" opacity="0.6" />
          <g className="jarvis-core-heart">
            <path d="M62 78H138L100 143Z" fill="#010814" stroke="#010814" strokeWidth="14" strokeLinejoin="round" />
            <path d="M66 81H134L100 138Z" fill="none" stroke="#eafcff" strokeWidth="4" strokeLinejoin="round" />
          </g>
        </svg>
      </button>
      {showLabel && (
        <span className="text-xs" role="status" style={{ color: 'var(--color-text-secondary)' }}>{label}</span>
      )}
    </div>
  );
}
