import { type ComputerState, findComputer, useComputerStore } from '../../lib/computer';
import { Section, SettingRow } from './parts';

const STATES: Record<ComputerState, { label: string; description: string }> = {
  ready: { label: 'Connected', description: 'Jarvis can control this computer. Just ask him.' },
  waiting: {
    label: 'Waiting for your permission',
    description: 'Your browser is asking if this page may connect to apps on this device. Choose Allow.',
  },
  blocked: {
    label: 'Blocked by your browser',
    description: 'Click the icon left of the address, allow "Apps on device", then reload this page.',
  },
  off: {
    label: 'Turned off',
    description: 'Click the blue Jarvis icon next to the clock and tick "Let Jarvis control this computer".',
  },
  missing: {
    label: 'Not connected',
    description: 'Download the clap helper below again and open it. It also controls the computer.',
  },
};

/** Whether Jarvis can do things on this computer, and what to do if not. */
export function ComputerControl() {
  const state = useComputerStore((s) => s.state);
  const { label, description } = STATES[state];
  return (
    <Section title="Computer control">
      <SettingRow label={label} description={description}>
        {state !== 'ready' && (
          <button
            type="button"
            onClick={() => void findComputer()}
            className="px-3 py-1.5 rounded-lg text-sm font-medium cursor-pointer whitespace-nowrap"
            style={{ background: 'var(--color-accent)', color: 'var(--color-on-accent)' }}
          >
            Try again
          </button>
        )}
      </SettingRow>
      <p className="text-xs mt-3" style={{ color: 'var(--color-text-tertiary)' }}>
        Say things like: "open Spotify", "close Discord", "volume to 30", "next song", "search YouTube for music", "type hello", "take a screenshot", "lock my computer". He does nothing while a game is running.
      </p>
    </Section>
  );
}
