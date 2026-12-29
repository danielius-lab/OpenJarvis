import { useEffect, useState } from 'react';
import { fetchPower, turnOff, type PowerInfo } from '../../lib/power';
import { Section, SettingRow } from './parts';

/** Turn Jarvis off by hand; he also does it himself when nobody uses him. */
export function PowerSettings() {
  const [info, setInfo] = useState<PowerInfo | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    fetchPower().then(setInfo, () => {});
  }, []);

  if (!info?.available) return null;

  const off = async () => {
    setBusy(true);
    if (!(await turnOff())) setInfo({ ...info, allowed: false });
    setBusy(false);
  };

  return (
    <Section title="Power">
      <SettingRow
        label="Turn Jarvis off"
        description={
          info.allowed === false
            ? 'GitHub did not let him turn himself off. He needs a key called JARVIS_POWER_KEY for that.'
            : `This saves your free hours. He also turns off by himself after ${info.minutes} minutes without a question.`
        }
      >
        <button
          type="button"
          onClick={() => void off()}
          disabled={busy}
          className="px-3 py-1.5 rounded-lg text-sm font-medium cursor-pointer whitespace-nowrap disabled:opacity-60"
          style={{ background: 'var(--color-accent)', color: 'var(--color-on-accent)' }}
        >
          {busy ? 'Turning off...' : 'Turn off'}
        </button>
      </SettingRow>
    </Section>
  );
}
