import { useEffect } from 'react';
import { type ComputerState, findComputer, lookAgain, useComputerStore } from '../../lib/computer';
import { DownloadHelper } from './DownloadHelper';
import { Section, SettingRow, Steps } from './parts';

/** Soon after the new app is opened, the browser should ask its question. */
const LOOK_MS = 4000;

const STATES: Record<ComputerState, { label: string; description: string; steps: string[] }> = {
  ready: { label: 'Connected', description: 'Jarvis can control this computer. Just ask him.', steps: [] },
  missing: {
    label: 'Not connected yet',
    description: 'Jarvis needs the newest clap app for this. An older one only hears claps.',
    steps: [
      'Press Download below. If the browser asks, choose Keep.',
      'Open the file. It takes the place of the clap app you already have.',
      'Come back to this page. When the browser asks if it may connect to apps on this device, choose Allow.',
      'This box now says "Connected". Say: "Jarvis, open Spotify".',
    ],
  },
  waiting: {
    label: 'Waiting for your permission',
    description: 'The clap app is there. Your browser has to let this page talk to it.',
    steps: [
      'Look for a question at the top left of this window, and choose Allow.',
      'If you see no question, press Try again.',
    ],
  },
  blocked: {
    label: 'Blocked by your browser',
    description: 'This page is not allowed to talk to the clap app.',
    steps: [
      'Click the icon left of the address, at the top.',
      'Turn on "Apps on device".',
      'Reload this page.',
    ],
  },
  off: {
    label: 'Turned off',
    description: 'The clap app is running, but it may not control this computer.',
    steps: [
      'Click the blue Jarvis icon next to the clock. It can hide behind the small arrow there.',
      'Tick "Let Jarvis control this computer".',
      'Press Try again.',
    ],
  },
};

/** Whether Jarvis can do things on this computer, and what to do if not. */
export function ComputerControl() {
  const state = useComputerStore((s) => s.state);
  const { label, description, steps } = STATES[state];

  useEffect(() => {
    if (state !== 'missing') return;
    const timer = setInterval(lookAgain, LOOK_MS);
    return () => clearInterval(timer);
  }, [state]);

  return (
    <Section title="Computer control">
      <SettingRow label={label} description={description}>
        {state !== 'ready' && state !== 'missing' && (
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
      {steps.length > 0 && <Steps steps={steps} />}
      {state === 'missing' && <DownloadHelper />}
      <p className="text-xs mt-3" style={{ color: 'var(--color-text-tertiary)' }}>
        {state === 'ready' ? 'Say' : 'Then you can say'} things like: "open Spotify", "close Discord", "volume to 30", "next song", "search YouTube for music", "type hello", "take a screenshot", "lock my computer". He does nothing while a game is running.
      </p>
    </Section>
  );
}
