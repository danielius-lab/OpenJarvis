import { useEffect, useState } from 'react';
import { fetchOnlineVoice, saveOnlineVoice, type OnlineVoiceStatus } from '../../lib/api';
import { useAppStore } from '../../lib/store';
import { useTtsStore } from '../../lib/tts';
import { SettingRow } from './parts';

const inputStyle = {
  background: 'var(--color-bg-secondary)',
  color: 'var(--color-text)',
  border: '1px solid var(--color-border)',
};

/** Connect the voice the user made on ElevenLabs. */
export function ElevenLabsRow() {
  const [status, setStatus] = useState<OnlineVoiceStatus | null>(null);
  const [open, setOpen] = useState(false);
  const [key, setKey] = useState('');
  const [voiceId, setVoiceId] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    fetchOnlineVoice().then((s) => {
      setStatus(s);
      setVoiceId(s.voice_id);
    }, () => {});
  }, []);

  const save = async () => {
    setSaving(true);
    setError('');
    try {
      setStatus(await saveOnlineVoice(key, voiceId));
      setKey('');
      setOpen(false);
      // Use it at once, even if another voice was picked before.
      useAppStore.getState().updateSettings({ serverVoice: 'elevenlabs' });
      await useTtsStore.getState().refreshHealth();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save.');
    } finally {
      setSaving(false);
    }
  };

  if (!status) return null;
  return (
    <div>
      <SettingRow
        label="ElevenLabs"
        description={
          status.problem
            ? `${status.problem} Jarvis speaks with his old voice until it works again.`
            : status.set
              ? 'Jarvis speaks with your own voice. When the free credits run out, his old voice takes over.'
              : 'Speak with the voice you made. The key is kept where Jarvis runs, not here.'
        }
      >
        <button
          type="button"
          onClick={() => setOpen(!open)}
          className="px-3 py-1.5 rounded-lg text-xs cursor-pointer whitespace-nowrap"
          style={inputStyle}
        >
          {open ? 'Close' : status.set ? 'Change' : 'Connect'}
        </button>
      </SettingRow>
      {open && (
        <form
          className="py-3 flex flex-col gap-2 text-xs"
          style={{ color: 'var(--color-text-secondary)' }}
          onSubmit={(e) => {
            e.preventDefault();
            void save();
          }}
        >
          <p>
            1. Open{' '}
            <a className="underline" href="https://elevenlabs.io/app/settings/api-keys" target="_blank" rel="noreferrer">
              your ElevenLabs keys
            </a>
            {' '}and create a key with access to Text to Speech.
          </p>
          <p>2. Copy it, paste it here and press Save.</p>
          <input
            type="password"
            autoComplete="off"
            aria-label="ElevenLabs key"
            placeholder={status.set ? 'Key (empty keeps the saved one)' : 'Key'}
            value={key}
            onChange={(e) => setKey(e.target.value)}
            className="text-sm px-3 py-2 rounded-lg outline-none"
            style={inputStyle}
          />
          <label className="flex flex-col gap-1">
            Voice ID
            <input
              value={voiceId}
              onChange={(e) => setVoiceId(e.target.value)}
              className="text-sm px-3 py-2 rounded-lg outline-none"
              style={inputStyle}
            />
          </label>
          <button
            type="submit"
            disabled={saving || (!key.trim() && !status.set)}
            className="self-start px-3 py-2 rounded-lg text-sm cursor-pointer disabled:opacity-50"
            style={{ background: 'var(--color-accent)', color: 'var(--color-on-accent)' }}
          >
            {saving ? 'Trying the voice...' : 'Save'}
          </button>
          {error && <div role="alert" style={{ color: 'var(--color-error)' }}>{error}</div>}
        </form>
      )}
    </div>
  );
}
