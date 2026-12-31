import { useEffect, useState } from 'react';
import { Play, Square } from 'lucide-react';
import { browserVoiceSupported, loadVoices, pickVoice } from '../../lib/browser-voice';
import { useAppStore } from '../../lib/store';
import { useTtsStore } from '../../lib/tts';

const BLENDS: Record<string, string> = {
  jarvis: 'Jarvis (the first voice)',
  jarvis_calm: 'Jarvis, calm (British)',
  jarvis_deep: 'Jarvis, deep (British)',
  jarvis_elegant: 'Jarvis, elegant (British)',
};

/** Kokoro ids read like bm_george: accent, gender, name. */
function serverVoiceLabel(id: string): string {
  if (BLENDS[id]) return BLENDS[id];
  const match = /^([ab])[fm]_(\w)(\w*)$/.exec(id);
  if (!match) return id;
  return `${match[2].toUpperCase()}${match[3]} (${match[1] === 'b' ? 'British' : 'American'})`;
}

const PREVIEW_ID = 'voice-preview';

function VoiceSlider({ label, low, high, min, max, value, onChange }: {
  label: string;
  low: string;
  high: string;
  min: number;
  max: number;
  value: number;
  onChange: (value: number) => void;
}) {
  return (
    <label className="flex items-center gap-3 text-xs" style={{ color: 'var(--color-text-secondary)' }}>
      <span className="w-12">{label}</span>
      <span className="w-10 text-right">{low}</span>
      <input
        type="range"
        className="flex-1"
        min={min}
        max={max}
        step={0.05}
        value={value}
        onChange={(e) => onChange(Number(e.target.value))}
        style={{ accentColor: 'var(--color-accent)' }}
      />
      <span className="w-10">{high}</span>
    </label>
  );
}

/** Pick and shape the voice Jarvis speaks with, from the server or the browser. */
export function JarvisVoiceControls({ onSaved }: { onSaved: () => void }) {
  const settings = useAppStore((s) => s.settings);
  const updateSettings = useAppStore((s) => s.updateSettings);
  const { speak, stop, ensureHealth, serverVoices, speakingId, error, errorId } = useTtsStore();
  const [voices, setVoices] = useState<SpeechSynthesisVoice[] | null>(null);

  useEffect(() => {
    let mounted = true;
    void ensureHealth();
    if (browserVoiceSupported()) void loadVoices().then((list) => mounted && setVoices(list));
    return () => {
      mounted = false;
    };
  }, [ensureHealth]);

  const save = (partial: Parameters<typeof updateSettings>[0]) => {
    updateSettings(partial);
    onSaved();
  };
  const previewing = speakingId === PREVIEW_ID;
  const onServer = serverVoices.length > 0;
  const automatic = voices ? pickVoice(voices, '') : undefined;

  if (!onServer && voices?.length === 0) {
    return (
      <div className="text-xs py-3" style={{ color: 'var(--color-text-secondary)' }}>
        This browser has no voices installed. Try Chrome or Edge.
      </div>
    );
  }

  return (
    <div className="py-3 flex flex-col gap-3" style={{ borderBottom: '1px solid var(--color-border-subtle)' }}>
      <div className="flex items-center gap-2">
        <select
          aria-label="Jarvis voice"
          value={onServer ? settings.serverVoice || serverVoices[0] : settings.voiceName}
          onChange={(e) => save(onServer ? { serverVoice: e.target.value } : { voiceName: e.target.value })}
          className="flex-1 min-w-0 text-sm px-3 py-2 rounded-lg outline-none"
          style={{
            background: 'var(--color-bg-secondary)',
            color: 'var(--color-text)',
            border: '1px solid var(--color-border)',
          }}
        >
          {onServer && serverVoices.map((id) => (
            <option key={id} value={id}>{serverVoiceLabel(id)}</option>
          ))}
          {!onServer && <option value="">Automatic{automatic ? ` (${automatic.name})` : ''}</option>}
          {!onServer && voices?.map((v) => (
            <option key={v.voiceURI} value={v.name}>
              {v.name}{v.localService ? '' : ' (online)'}
            </option>
          ))}
        </select>
        <button
          onClick={() => (previewing
            ? stop()
            : void speak(PREVIEW_ID, 'Welcome home, sir. All systems are online.'))}
          className="flex items-center gap-1.5 px-3 py-2 rounded-lg text-sm cursor-pointer"
          style={{ background: 'var(--color-accent)', color: 'var(--color-on-accent)' }}
        >
          {previewing ? <Square size={14} /> : <Play size={14} />}
          {previewing ? 'Stop' : 'Test voice'}
        </button>
      </div>
      {!onServer && (
        <VoiceSlider
          label="Depth" low="Deep" high="High" min={0.5} max={1.5}
          value={settings.voicePitch} onChange={(voicePitch) => save({ voicePitch })}
        />
      )}
      <VoiceSlider
        label="Speed" low="Slow" high="Fast" min={0.6} max={1.6}
        value={settings.voiceRate} onChange={(voiceRate) => save({ voiceRate })}
      />
      {errorId === PREVIEW_ID && error && (
        <div role="alert" className="text-xs" style={{ color: 'var(--color-error)' }}>{error}</div>
      )}
      <div className="text-xs" style={{ color: 'var(--color-text-tertiary)' }}>
        {onServer
          ? 'Spoken by your own Jarvis server. English voices only.'
          : "Voices marked (online) send the spoken text to your browser's maker. The others stay on this device."}
      </div>
    </div>
  );
}
